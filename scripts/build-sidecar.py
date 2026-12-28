#!/usr/bin/env python3
"""Build the self-contained Juno inference sidecar with PyInstaller.

This produces a single-file executable from ``sidecar/main.py`` and copies it
into ``src-tauri/binaries`` using the name Tauri expects for an ``externalBin``:

    juno-sidecar-<rust-target-triple>[.exe]

Run it on each OS you want to ship for (Windows -> .exe, macOS -> mach-o).
It works identically on Windows and macOS; only the produced binary differs.

Usage (from the project root, inside the Python venv):

    python scripts/build-sidecar.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIDECAR_ENTRY = ROOT / "sidecar" / "main.py"
BINARIES_DIR = ROOT / "src-tauri" / "binaries"
BUILD_DIR = ROOT / "build" / "pyinstaller"
DIST_DIR = ROOT / "build" / "dist"


def rust_target_triple() -> str:
    """Return the host Rust target triple (e.g. x86_64-pc-windows-msvc)."""
    try:
        out = subprocess.check_output(["rustc", "-Vv"], text=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(
            "Could not run `rustc -Vv`. Install Rust (https://rustup.rs) first."
        ) from exc
    for line in out.splitlines():
        if line.startswith("host:"):
            return line.split(":", 1)[1].strip()
    raise SystemExit("Could not determine Rust host target triple from rustc output.")


def ensure_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("Installing PyInstaller into the current environment...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])


def build() -> Path:
    ensure_pyinstaller()
    # The page for the owner's other devices, which the sidecar serves.
    subprocess.check_call(["npx.cmd" if os.name == "nt" else "npx", "vite", "build", "-c", "vite.remote.config.ts"], cwd=str(ROOT))
    if os.name == "nt":
        # Writes the Python description of Windows' accessibility interface, to bundle it.
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        "juno-sidecar",
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(BUILD_DIR),
        # Models run in Unsloth's llama-server, which has GPU support and Qwen4.
        "--exclude-module",
        "llama_cpp",
        # Pi loads this file itself.
        "--add-data",
        f"{ROOT / 'sidecar' / 'agent_extension.ts'}{os.pathsep}.",
        "--add-data",
        f"{ROOT / 'build' / 'remote'}{os.pathsep}remote",
        # ddgs finds its search engines at runtime, so PyInstaller can't see them.
        "--collect-all",
        "ddgs",
        # bleak (Bluetooth) picks its Windows part at runtime.
        *(["--collect-all", "winrt", "--collect-submodules", "bleak"] if os.name == "nt" else []),
        *(["--collect-submodules", "comtypes.gen"] if os.name == "nt" else []),
        # uvicorn imports its protocol/loop backends lazily.
        "--collect-submodules",
        "uvicorn",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        # Let `import engine` resolve from the sidecar folder.
        "--paths",
        str(ROOT / "sidecar"),
        str(SIDECAR_ENTRY),
    ]

    print("Running:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(ROOT))

    exe_name = "juno-sidecar.exe" if os.name == "nt" else "juno-sidecar"
    produced = DIST_DIR / exe_name
    if not produced.exists():
        raise SystemExit(f"PyInstaller did not produce {produced}")
    return produced


def main() -> None:
    triple = rust_target_triple()
    produced = build()

    BINARIES_DIR.mkdir(parents=True, exist_ok=True)
    suffix = ".exe" if os.name == "nt" else ""
    target = BINARIES_DIR / f"juno-sidecar-{triple}{suffix}"
    shutil.copy2(produced, target)
    if os.name != "nt":
        target.chmod(0o755)

    print("\nSidecar ready:")
    print(f"  {target}")
    print("\nYou can now run `npm run tauri:dev` or `npm run tauri:build`.")


if __name__ == "__main__":
    main()
