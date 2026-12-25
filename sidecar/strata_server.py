"""Run a model through Strata, a faster engine for mixture-of-experts models on small cards.

Strata keeps its own prepared copy of a model. `~/.juno/strata/models` holds one settings file
per prepared model; other models, and PCs without Strata, keep using llama-server.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import engine_plan
from llama_server import LlamaServer

STRATA = Path.home() / ".juno" / "strata"
MODELS = STRATA / "models"
_PROGRAM = STRATA / "terminal" / "current"

# The engine needs this much memory besides its copy of the experts.
_ENGINE_RAM_MIB = 1536
# With less of the model in memory than this, llama-server is just as fast.
_MIN_COPY_MIB = 8 * 1024
# How much to reserve so that Windows enlarges its page file, and what other apps keep meanwhile.
_HOLD_GIB = 30
_SPARE_COMMIT_MIB = 2048
# What the engine must find free when it decides how much of the model to copy to memory.
_ENGINE_COMMIT_MIB = 16 * 1024
# Enlarging the page file must leave this much of the disk free.
_SPARE_DISK_GIB = 8


def settings_for(model_path: Path) -> dict | None:
    """The prepared settings for this model file, if Strata has it and nothing is missing."""
    if sys.platform != "win32" or not (_PROGRAM / "strata.py").is_file():
        return None
    for file in MODELS.glob("*.json"):
        try:
            settings = json.loads(file.read_text("utf-8"))
            if Path(settings["own_gguf_files"]["shard1"]) != model_path:
                continue
            args = settings["args"]
            files = [args[args.index(option) + 1] for option in ("--pack", "--native", "--ple-gguf")]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if all(Path(path).exists() for path in files):
            return settings
    return None


def memory_copy_mib(needed_mib: int, free_mib: int) -> int | None:
    """How much of the model to copy to memory, or None when too little is free to be worth it."""
    room = free_mib - engine_plan.KEEP_RAM_MIB - _ENGINE_RAM_MIB
    copy = min(needed_mib, room)
    return copy if copy >= min(_MIN_COPY_MIB, needed_mib) else None


class StrataServer(LlamaServer):
    """Offers the same requests as llama-server, so only starting it is different."""

    name = "Strata"

    def _launch(self, model_path: Path, mmproj_path: Path | None) -> None:
        settings = settings_for(model_path)
        if settings is None:
            raise RuntimeError("Strata has no prepared copy of this model.")
        copy = memory_copy_mib(settings["juno_memory_copy_mib"], engine_plan.free_ram_mib())
        if copy is None:
            raise RuntimeError("Too little memory is free for Strata.")

        args = settings["args"]
        budget = ["--resident-budget-gib", f"{copy / 1024:.2f}"]
        # Strata only respects options that are also listed as the user's own choice.
        chosen = settings.get("user_args", []) + budget
        settings |= {"args": args + chosen, "user_args": chosen, "api_key": self.api_key,
                     "host": "127.0.0.1", "port": self.port, "open_browser": False}
        self.context_size = int(args[args.index("--max-context") + 1])
        self.pictures = isinstance(settings.get("vision"), dict)
        run = STRATA / "juno-run.json"
        run.write_text(json.dumps(settings, indent=1), "utf-8")

        env = os.environ | {
            "STRATA_DATA_DIR": str(STRATA / "data"),
            "STRATA_COMPONENTS_DIR": str(STRATA / "components"),
            "PYTHONUTF8": "1",
        }
        for name in ("JUNO_TOKEN", "PYTHONHOME", "PYTHONPATH"):
            env.pop(name, None)
        engine_log = Path(settings["log"])
        if _disk_has_room():
            grown = threading.Event()
            threading.Thread(target=_hold_page_file, args=(engine_log, _size(engine_log), grown), daemon=True).start()
            grown.wait(25)
        self._start([str(_PROGRAM / "python" / "python.exe"), str(_PROGRAM / "strata.py"), "serve",
                     "--profile", str(run), "--host", "127.0.0.1", "--port", str(self.port),
                     "--offline", "--quiet"], env)


def _disk_has_room() -> bool:
    growth = _HOLD_GIB + (_SPARE_COMMIT_MIB - engine_plan.free_commit_mib()) / 1024
    free = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\").free / 2**30
    return free - max(growth, 0) >= _SPARE_DISK_GIB


def _size(path: Path) -> int:
    return path.stat().st_size if path.exists() else 0


def _hold_page_file(engine_log: Path, start: int, grown: threading.Event) -> None:
    """Makes Windows enlarge its automatic page file until the engine has planned its memory.

    Windows counts the card's memory against memory plus page file. The engine sees that sum as
    too small and leaves the model on the disk, although Windows would enlarge the page file as
    soon as anything asked for more. So this asks first. The memory is reserved but never used.
    It has to be held until the last moment: an unused page file shrinks again within seconds.
    """
    kernel = ctypes.WinDLL("kernel32")
    kernel.VirtualAlloc.restype = ctypes.c_void_p
    kernel.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32]
    kernel.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32]
    held: list[int] = []
    planning = False  # the engine is about to take its memory
    deadline = time.monotonic() + 120
    try:
        while time.monotonic() < deadline:
            free = engine_plan.free_commit_mib()
            if planning:
                # Hand it over bit by bit. Letting go at once shrinks the file too early.
                if free < _ENGINE_COMMIT_MIB and held:
                    kernel.VirtualFree(held.pop(), 0, 0x8000)
                    continue
            elif len(held) < _HOLD_GIB and free > _SPARE_COMMIT_MIB + 1024:
                address = kernel.VirtualAlloc(None, 1 << 30, 0x3000, 4)  # reserve and commit
                if address:
                    held.append(address)
                    continue
            if len(held) == _HOLD_GIB:
                grown.set()
            if _size(engine_log) > start:
                with open(engine_log, "rb") as log:
                    log.seek(start)
                    text = log.read()
                planning = b"expert cache auto" in text
                if b"FileExpertSource: RAM budget" in text:
                    break
            time.sleep(0.02 if planning else 0.1)
    finally:
        grown.set()
        for address in held:
            kernel.VirtualFree(address, 0, 0x8000)
