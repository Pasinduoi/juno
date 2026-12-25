"""Works out how to split a mixture-of-experts model between the graphics card and memory.

A model like Qwen4-35B-A3B is bigger than a 12 GB card. llama-server's own plan keeps every
expert in normal memory. On a 32 GB PC they don't fit next to the open apps, so Windows reads
them from the disk again and again, and answers come out at a third of the possible speed.
This keeps as many whole layers on the card as it takes for the rest to really fit in memory.
"""

from __future__ import annotations

import os
import re
import struct
import subprocess
import sys
from pathlib import Path

_MIB = 1024 * 1024
_SCALARS = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_EXPERTS = re.compile(rb"blk\.(\d+)\.ffn_\w+_exps\.")
_DRAFTING = re.compile(rb"blk\.(\d+)\.nextn\.")

# Memory left for Windows and other apps once the experts are loaded.
KEEP_RAM_MIB = 3584
# What the card needs besides experts: the other weights, the conversation and work space.
CARD_BASE_MIB = 3500
# At least this much of the card is used to keep the most used experts of the other layers.
MIN_CACHE_MIB = 1024


def expert_layers(model_path: Path) -> list[int]:
    """The size in MiB of each layer's experts, or [] when it isn't that kind of model."""
    sizes: dict[int, int] = {}
    drafting: set[int] = set()  # layers that only guess ahead, which aren't loaded
    try:
        for shard in _shards(model_path):
            for name, size in _tensors(shard):
                if found := _DRAFTING.match(name):
                    drafting.add(int(found[1]))
                if found := _EXPERTS.match(name):
                    layer = int(found[1])
                    sizes[layer] = sizes.get(layer, 0) + size
    except (OSError, struct.error, KeyError, ValueError):
        return []
    return [sizes[layer] // _MIB for layer in sorted(sizes) if layer not in drafting]


def _shards(path: Path) -> list[Path]:
    found = re.fullmatch(r"(.+)-00001-of-(\d{5})\.gguf", path.name)
    if not found:
        return [path]
    return [path.with_name(f"{found[1]}-{i:05d}-of-{found[2]}.gguf") for i in range(1, int(found[2]) + 1)]


def _tensors(path: Path) -> list[tuple[bytes, int]]:
    """Names and sizes of the tensors in a GGUF file, from its header only."""
    with open(path, "rb") as f:
        def number(kind: str) -> int:
            return struct.unpack("<" + kind, f.read(struct.calcsize(kind)))[0]

        def skip(value_type: int) -> None:
            if value_type == 8:
                f.seek(number("Q"), 1)
            elif value_type == 9:
                item, count = number("I"), number("Q")
                if item in _SCALARS:
                    f.seek(_SCALARS[item] * count, 1)
                else:
                    for _ in range(count):
                        skip(item)
            else:
                f.seek(_SCALARS[value_type], 1)

        if f.read(4) != b"GGUF":
            raise ValueError("not a GGUF file")
        number("I")
        tensor_count, key_count = number("Q"), number("Q")
        alignment = 32
        for _ in range(key_count):
            key, value_type = f.read(number("Q")), number("I")
            if key == b"general.alignment" and value_type == 4:
                alignment = number("I")
            else:
                skip(value_type)
        entries = []
        for _ in range(tensor_count):
            name = f.read(number("Q"))
            f.seek(8 * number("I") + 4, 1)  # dimensions and type
            entries.append((number("Q"), name))
        data = -(-f.tell() // alignment) * alignment
    entries.sort()
    ends = [offset for offset, _ in entries[1:]] + [path.stat().st_size - data]
    return [(name, end - offset) for (offset, name), end in zip(entries, ends)]


def free_ram_mib() -> int:
    if sys.platform != "win32":
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // _MIB
    return _windows_memory().free // _MIB


def free_commit_mib() -> int:
    """What Windows can still promise to programs: free memory plus free page file."""
    return _windows_memory().free_page // _MIB


def _windows_memory():
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (name, ctypes.c_uint64) for name in
            ("total", "free", "total_page", "free_page", "total_virtual", "free_virtual", "extended")]

    status = Status(length=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status


def free_card_mib() -> int:
    """Free memory of the NVIDIA card with the most of it, or 0 without one."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        return max((int(line) for line in out.split()), default=0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def layers_in_memory(experts: list[int], ram_mib: int, card_mib: int, margin_mib: int) -> int | None:
    """How many layers keep their experts in normal memory, or None if no split fits.

    As many as fit, because the card's cache then has the most room for the experts in use.
    """
    for count in range(len(experts), 0, -1):
        in_ram, on_card = sum(experts[:count]), sum(experts[count:])
        if in_ram + KEEP_RAM_MIB <= ram_mib:
            fits = CARD_BASE_MIB + on_card + MIN_CACHE_MIB + margin_mib <= card_mib
            return count if fits else None
    return None
