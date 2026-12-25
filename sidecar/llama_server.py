"""Run models through llama-server: Qwen4 always, and every model in the desktop app.

`LlamaServer` offers the small part of `llama_cpp.Llama` that engine.py uses, so
the rest of the sidecar doesn't need to know which engine is running. It uses the
llama-server that Unsloth Desktop installs.

Optional environment overrides:
  LLAMA_SERVER_PATH  path to a different llama-server.exe
  N_CTX              context size (default 32768 here)
  LLAMA_PLAN         "off" to leave the split between card and memory to llama-server
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import struct
import subprocess
import sys
import time
from collections.abc import Generator
from pathlib import Path

import httpx

import engine_plan

_UNSLOTH = Path.home() / ".unsloth"
_SERVER_ARCHES = ("qwen4",)
_LOAD_TIMEOUT_S = 300


def _log_path() -> Path:
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent.parent / "llama-server.log"
    # The packaged app unpacks to a temporary folder, so log somewhere that lasts.
    folder = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "com.terminal.desktop"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "llama-server.log"


_LOG_PATH = _log_path()

# Unsloth's recommended Qwen4 settings with thinking off. They replace engine.py's
# repeat_penalty, which is tuned for the older models.
_QWEN4_SAMPLING = {
    "top_p": 0.8,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 1.5,
    "repeat_penalty": 1.0,
}
# And with thinking on.
_QWEN4_THINKING = {
    "temperature": 0.6,
    "top_p": 0.95,
    "top_k": 20,
    "min_p": 0.0,
    "presence_penalty": 0.0,
    "repeat_penalty": 1.0,
}
# Free graphics memory kept for the screen and other apps, in MiB.
_CARD_MARGIN = 1024


def read_architecture(model_path: Path) -> str:
    """Return general.architecture from a GGUF header ("" if it isn't the first key)."""
    try:
        with open(model_path, "rb") as f:
            if f.read(4) != b"GGUF":
                return ""
            f.read(4 + 8 + 8)  # version, tensor count, key count
            key = f.read(min(struct.unpack("<Q", f.read(8))[0], 256))
            if key != b"general.architecture" or struct.unpack("<I", f.read(4))[0] != 8:
                return ""
            size = min(struct.unpack("<Q", f.read(8))[0], 256)
            return f.read(size).decode("utf-8", "replace")
    except (OSError, struct.error):
        return ""


def needs_llama_server(model_path: Path) -> bool:
    return read_architecture(model_path).startswith(_SERVER_ARCHES)


def _server_exe() -> Path:
    override = os.environ.get("LLAMA_SERVER_PATH", "").strip()
    name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    candidates = [Path(override)] if override else [
        _UNSLOTH / "llama.cpp" / "build" / "bin" / "Release" / name,
        _UNSLOTH / "llama.cpp" / "build" / "bin" / name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "This model needs Unsloth's llama-server, which was not found at "
        f"{candidates[0]}. Install Unsloth Desktop or set LLAMA_SERVER_PATH."
    )


def _server_env() -> dict[str, str]:
    """Without Unsloth's CUDA libraries on PATH, llama-server silently uses the CPU."""
    env = os.environ.copy()
    torch_lib = _UNSLOTH / "studio" / "unsloth_studio" / "Lib" / "site-packages" / "torch" / "lib"
    if torch_lib.is_dir():
        env["PATH"] = str(torch_lib) + os.pathsep + env.get("PATH", "")
    return env


def release_children(job: object | None) -> None:
    """Let programs started inside the job keep running after its handle is closed."""
    if job and sys.platform == "win32":
        import ctypes

        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION is 144 bytes on 64-bit; all zero = no limits.
        ctypes.windll.kernel32.SetInformationJobObject(
            ctypes.c_void_p(job), 9, ctypes.byref(ctypes.create_string_buffer(144)), 144
        )


def kill_with_parent(process: subprocess.Popen) -> object | None:
    """Tie the process to this one, so closing the sidecar window frees the GPU.

    Returns a job handle that must stay referenced while the process runs.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    job = kernel32.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    ok = job and kernel32.SetInformationJobObject(
        job, 9, ctypes.byref(limits), ctypes.sizeof(limits)  # 9 = extended limits
    ) and kernel32.AssignProcessToJobObject(job, int(process._handle))
    if not ok:
        print("Warning: a helper process may outlive the sidecar.", file=sys.stderr)
        if job:
            kernel32.CloseHandle(job)
        return None
    return job


def _fast_split(model_path: Path) -> list[str]:
    """Options that keep a mixture-of-experts model out of the page file, or [] if it can't be done."""
    if os.environ.get("LLAMA_PLAN", "").lower() == "off":
        return []
    experts = engine_plan.expert_layers(model_path)
    if not experts:
        return []
    layers = engine_plan.layers_in_memory(
        experts, engine_plan.free_ram_mib(), engine_plan.free_card_mib(), _CARD_MARGIN)
    if layers is None:
        return []
    return [
        "--n-cpu-moe", str(layers), "--moe-cache-fit", "--load-mode", "none",
        "--ubatch-size", "2048", "--fit-target", str(_CARD_MARGIN),
        # Pictures are read by the processor, so the card's memory is all for answering.
        "--no-mmproj-offload",
    ]


class LlamaServer:
    # Whether pictures can be sent; a subclass may only know once it is running.
    pictures = True
    # Shown in Settings, so a slow fallback doesn't go unnoticed.
    name = "llama.cpp"

    def __init__(self, model_path: Path, mmproj_path: Path | None = None) -> None:
        self._sampling = _QWEN4_SAMPLING if needs_llama_server(model_path) else {}
        self.pictures = mmproj_path is not None
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        # A random key stops other pages or programs from using this server.
        # The agent connects to the same server, because only one model fits on the GPU.
        self.api_key = secrets.token_hex(16)
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.context_size = int(os.environ.get("N_CTX", "32768"))
        self._process = self._job = None
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=httpx.Timeout(10, read=None),
            trust_env=False,  # never send local traffic through a system proxy
        )
        try:
            self._launch(model_path, mmproj_path)
        except BaseException:
            self.close()
            raise

    def _launch(self, model_path: Path, mmproj_path: Path | None) -> None:
        env = _server_env()
        env["LLAMA_API_KEY"] = self.api_key
        env.pop("JUNO_TOKEN", None)
        args = [
            str(_server_exe()),
            "-m", str(model_path),
            "-c", str(self.context_size),
            "-np", "1",
            # Remembers the other conversation when chat and agent take turns.
            "--cache-ram", "2048",
            # The default; a request can still ask for thinking.
            "--reasoning", "off",
            "--host", "127.0.0.1",
            "--port", str(self.port),
        ]
        careful = []
        if mmproj_path is not None:
            args += ["--mmproj", str(mmproj_path)]
            # Reading a picture on the card needs about 2 GB of free graphics memory. With the
            # default 1 GB, other open apps use it up and picture messages never get an answer.
            careful = ["--fit-target", os.environ.get("FIT_TARGET_MIB", "2048")]
        if fast := _fast_split(model_path):
            try:
                self._start(args + fast, env)
                return
            except (RuntimeError, OSError):
                # Another app took the memory in the meantime: slower, but this always loads.
                self._stop()
        if engine_plan.expert_layers(model_path):
            self.name = "llama.cpp, slow mode: too little free memory"
        self._start(args + careful, env)

    def _start(self, args: list[str], env: dict[str, str]) -> None:
        with open(_LOG_PATH, "wb") as log:
            self._process = subprocess.Popen(
                args, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        self._job = kill_with_parent(self._process)
        self._wait_until_ready()

    def _wait_until_ready(self) -> None:
        deadline = time.monotonic() + _LOAD_TIMEOUT_S
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                raise RuntimeError(f"The engine could not load the model. See {_LOG_PATH}")
            try:
                health = self._client.get("/health", timeout=2)
                if health.status_code == 200 and health.json().get("loaded", True):
                    return
            except (httpx.HTTPError, ValueError):
                pass
            time.sleep(0.5)
        raise TimeoutError(f"The engine took too long to load the model. See {_LOG_PATH}")

    def create_chat_completion(self, messages: list[dict], stream: bool = False,
                               think: bool = False, **options):
        body = {**options, **self._sampling, "messages": messages, "stream": stream,
                "chat_template_kwargs": {"enable_thinking": think}}
        if think and self._sampling:
            body.update(_QWEN4_THINKING)
        if stream:
            return self._stream(body)
        response = self._client.post("/v1/chat/completions", json=body)
        self._check(response)
        return response.json()

    def _stream(self, body: dict) -> Generator[dict, None, None]:
        # Closing this generator drops the connection, which stops generation.
        with self._client.stream("POST", "/v1/chat/completions", json=body) as response:
            if response.is_error:
                response.read()
            self._check(response)
            for line in response.iter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:].strip()
                if data == "[DONE]":
                    return
                chunk = json.loads(data)
                if "error" in chunk:
                    raise RuntimeError(chunk["error"].get("message", "Generation failed"))
                if chunk.get("choices"):
                    yield chunk

    @staticmethod
    def _check(response: httpx.Response) -> None:
        if not response.is_error:
            return
        try:
            message = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = f"llama-server returned HTTP {response.status_code}"
        raise RuntimeError(message)

    def close(self) -> None:
        self._client.close()
        self._stop()

    def _stop(self) -> None:
        if self._process and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(15)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(5)
        if self._job:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._job))
            self._job = None
