"""Local inference sidecar for Juno."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import string
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator


def _register_nvidia_dll_dirs() -> None:
    """Add nvidia-* pip package bin/ dirs to Windows DLL search path.

    nvidia-cuda-runtime-cu12 and nvidia-cublas-cu12 install their DLLs under
    <venv>/Lib/site-packages/nvidia/<pkg>/bin/. We must register them via both
    os.add_dll_directory() and PATH, then pre-load the CUDA DLLs explicitly so
    they are in memory before llama_cpp tries to load ggml-cuda.dll.
    """
    if sys.platform != "win32":
        return
    import ctypes

    nvidia_root = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if not nvidia_root.is_dir():
        return

    bin_dirs: list[Path] = []
    for pkg_dir in nvidia_root.iterdir():
        bin_dir = pkg_dir / "bin"
        if bin_dir.is_dir():
            bin_dirs.append(bin_dir)
            try:
                os.add_dll_directory(str(bin_dir))
            except OSError:
                pass

    if bin_dirs:
        os.environ["PATH"] = (
            os.pathsep.join(str(d) for d in bin_dirs)
            + os.pathsep
            + os.environ.get("PATH", "")
        )

    # Pre-load CUDA runtime DLLs so Windows DLL loader has them in memory
    # before ggml-cuda.dll's implicit dependency resolution fires.
    for dll_name in ("cudart64_12.dll", "cublasLt64_12.dll", "cublas64_12.dll"):
        for bin_dir in bin_dirs:
            dll_path = bin_dir / dll_name
            if dll_path.exists():
                try:
                    ctypes.CDLL(str(dll_path), winmode=0)
                except OSError:
                    pass
                break


_register_nvidia_dll_dirs()

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

import chat_extras
import chat_memory
import engine
import remote
import voice_api
from agent import manager as agent_manager
from agent_api import router as agent_router
from webpages import PageError

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def resolve_model_path(raw: str) -> str:
    """Turn env/config paths into absolute paths (supports project-relative paths)."""
    if not raw.strip():
        return ""
    path = Path(raw.strip())
    if not path.is_absolute():
        path = (PROJECT_ROOT / path).resolve()
    return str(path)


def read_default_model_path() -> str:
    """Load the bundled default model path from config/default-model.json."""
    config_file = PROJECT_ROOT / "config" / "default-model.json"
    if not config_file.exists():
        return ""
    try:
        data = json.loads(config_file.read_text(encoding="utf-8"))
        raw = data.get("modelPath", "")
        return resolve_model_path(raw) if isinstance(raw, str) else ""
    except (json.JSONDecodeError, OSError):
        return ""


MODEL_PATH = resolve_model_path(os.environ.get("MODEL_PATH", "")) or read_default_model_path()
PORT = int(os.environ.get("PORT", "8765"))
HOST = os.environ.get("HOST", "127.0.0.1")

load_state: dict[str, str | None] = {"status": "idle", "error": None, "model": None}


class ChatMessage(BaseModel):
    role: str
    content: str | list  # list for multimodal content (image_url + text parts)
    files: list[str] = []  # attached files, by their number
    quote: str | None = Field(None, max_length=4000)  # part of an earlier answer that this is about
    plain: bool = False  # an answer that is known to be written without the web


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    system: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    internet_enabled: bool = False
    think: bool = False


def _load_model_sync() -> None:
    if not MODEL_PATH:
        load_state["status"] = "error"
        load_state["error"] = "MODEL_PATH is not set. Choose a .gguf file in Settings."
        return

    if not Path(MODEL_PATH).is_file():
        load_state["status"] = "error"
        load_state["error"] = f"Model file not found: {MODEL_PATH}"
        return

    load_state["status"] = "loading"
    load_state["error"] = None
    load_state["model"] = Path(MODEL_PATH).name

    try:
        engine.load_model(MODEL_PATH)
        load_state["status"] = "ready"
    except Exception as exc:  # noqa: BLE001
        load_state["status"] = "error"
        load_state["error"] = str(exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    agent_manager.start()
    voice_api.use_hotkeys()
    remote.remote.start()
    if MODEL_PATH:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, _load_model_sync)
    else:
        load_state["status"] = "idle"
        load_state["error"] = "No model configured"
    yield


app = FastAPI(title="Juno Sidecar", lifespan=lifespan)

# Any website can send requests to localhost, and the agent can change files. So only
# Juno's own window gets in: it knows the token, and other origins are refused.
ORIGINS = [
    "http://tauri.localhost", "https://tauri.localhost", "tauri://localhost",
    "http://localhost:5173", "http://127.0.0.1:5173",
]


def _load_token() -> str:
    """The desktop app passes a token. In browser mode Vite reads it from this file."""
    token = os.environ.pop("JUNO_TOKEN", "")
    if not token:
        token = secrets.token_urlsafe(32)
        path = Path.home() / ".juno" / "agent" / "token"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token, "utf-8")
    return token


TOKEN = _load_token()


@app.middleware("http")
async def only_this_app(request: Request, call_next):
    host = request.headers.get("host", "").rsplit(":", 1)[0]
    origin = request.headers.get("origin")
    if host not in ("localhost", "127.0.0.1") or (origin and origin not in ORIGINS):
        return JSONResponse({"detail": "Not allowed"}, 403)
    given = request.headers.get("x-juno-token", "")
    if request.url.path != "/health" and not secrets.compare_digest(given.encode(), TOKEN.encode()):
        return JSONResponse({"detail": "Not allowed"}, 401)
    return await call_next(request)


# Added last so it runs first and answers the browser's preflight requests.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(agent_router)
app.include_router(voice_api.router)
app.include_router(remote.router)


@app.get("/health")
def health() -> dict:
    return {
        "status": load_state["status"],
        "error": load_state["error"],
        "model": load_state["model"],
        "engine_loaded": engine.is_loaded(),
        "multimodal": engine.is_multimodal(),
        "engine": getattr(engine.current_server(), "name", None),
        "voice": voice_api.installed(),
    }


def _list_roots() -> list[dict]:
    """Top-level entry points: drive letters on Windows, '/' on POSIX."""
    if os.name == "nt":
        roots = []
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            if os.path.exists(root):
                roots.append({"name": root, "path": root, "is_dir": True})
        return roots
    return [{"name": "/", "path": "/", "is_dir": True}]


@app.get("/fs/list")
def fs_list(path: str | None = None) -> dict:
    """Browse the local filesystem so the UI can offer a real file picker.

    Only directories and *.gguf files are returned. Runs locally on the same
    machine as the user, so it can resolve absolute paths the model loader needs.
    """
    home = str(Path.home())

    # No path -> show roots (drives / '/').
    if not path:
        return {
            "path": "",
            "parent": None,
            "home": home,
            "separator": os.sep,
            "entries": _list_roots(),
        }

    try:
        base = Path(path).expanduser()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not base.exists() or not base.is_dir():
        raise HTTPException(status_code=400, detail="Not a directory")

    entries: list[dict] = []
    try:
        children = list(base.iterdir())
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")
    except OSError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    for child in children:
        name = child.name
        if name.startswith("."):  # hide dotfiles/dirs
            continue
        try:
            is_dir = child.is_dir()
        except OSError:
            continue
        if is_dir:
            entries.append({"name": name, "path": str(child), "is_dir": True})
        elif child.suffix.lower() == ".gguf":
            size = None
            try:
                size = child.stat().st_size
            except OSError:
                pass
            entries.append(
                {"name": name, "path": str(child), "is_dir": False, "size": size}
            )

    entries.sort(key=lambda e: (not e["is_dir"], e["name"].lower()))

    parent = str(base.parent)
    if parent == str(base):  # at a drive/filesystem root
        parent = None

    return {
        "path": str(base),
        "parent": parent,
        "home": home,
        "separator": os.sep,
        "entries": entries,
    }


@app.post("/reload")
async def reload_model(payload: dict[str, str]) -> dict:
    global MODEL_PATH
    path = resolve_model_path(payload.get("model_path", ""))
    if not path:
        raise HTTPException(status_code=400, detail="model_path is required")
    if not Path(path).is_file():
        # Refuse here, so a wrong path doesn't take down the model that's running.
        raise HTTPException(status_code=400, detail=f"Model file not found: {path}")
    if agent_manager.busy():
        raise HTTPException(status_code=409, detail="Stop the agent's task before changing the model.")

    MODEL_PATH = path
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, _load_model_sync)

    return {
        "status": load_state["status"],
        "error": load_state["error"],
        "model": load_state["model"],
    }


@app.post("/chat/files")
async def add_chat_file(request: Request, name: str) -> dict:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > chat_extras.MOST_BYTES:
            raise HTTPException(413, "This file is too big. The limit is 60 MB.")
    try:
        return await asyncio.get_running_loop().run_in_executor(None, chat_extras.add_file, name, bytes(data), engine.is_multimodal())
    except PageError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/chat/files/{file_id}")
def remove_chat_file(file_id: str) -> dict:
    try:
        chat_extras.remove_file(file_id)
    except KeyError as exc:
        raise HTTPException(404, "That no longer exists.") from exc
    return {"ok": True}


@app.post("/chat/cancel")
def cancel_chat() -> dict:
    engine.cancel_generation()
    return {"ok": True}


_MEMORY_CHANGED = "__MEMORY__"


@app.post("/chat")
async def chat(request: ChatRequest) -> StreamingResponse:
    if load_state["status"] != "ready":
        raise HTTPException(
            status_code=503,
            detail=load_state["error"] or "Model is not ready",
        )

    agent_manager.needed()
    messages = [m.model_dump() for m in request.messages]
    questions = chat_extras.questions(messages)
    chat = chat_extras.chat_key(messages)
    wish = chat_memory.request(messages, questions)
    system, question = chat_extras.prepare(messages, request.system, agent_manager.memory, engine.is_multimodal())
    temperature = request.temperature
    max_tokens = request.max_tokens
    internet_enabled = request.internet_enabled
    think = request.think

    async def event_stream() -> AsyncGenerator[str, None]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str | None] = asyncio.Queue()

        def run_stream() -> None:
            try:
                if wish:  # to remember or forget something: that first, so the answer can say how it went
                    engine.begin()
                    before = agent_manager.memory.mark()
                    note, say, whole = chat_memory.run(wish, engine.current_server(), agent_manager.memory, agent_manager.saving, engine.stopping())
                    if engine.stopping().is_set():
                        return
                    if agent_manager.memory.mark() != before:
                        if "Deleted from" not in note:  # what is forgotten has to go from this chat too
                            chat_extras.saved_in(chat, agent_manager.memory)
                        loop.call_soon_threadsafe(queue.put_nowait, _MEMORY_CHANGED)
                    if say:
                        loop.call_soon_threadsafe(queue.put_nowait, say if whole else f"{say}\n\n")
                    if whole:
                        return
                    chat_extras.put_before(messages[-1], note)
                for token in engine.stream_chat(
                    messages,
                    system=system,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    internet_enabled=internet_enabled,
                    think=think,
                    question=question,
                ):
                    loop.call_soon_threadsafe(queue.put_nowait, token)
            except Exception as exc:  # noqa: BLE001
                loop.call_soon_threadsafe(
                    queue.put_nowait, f"\n\n[Error: {exc}]"
                )
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        loop.run_in_executor(None, run_stream)

        _SEARCH_PREFIX = "__SEARCHING__:"
        while True:
            token = await queue.get()
            if token is None:
                yield "data: [DONE]\n\n"
                break
            if token == _MEMORY_CHANGED:
                yield f"data: {json.dumps({'memory': True})}\n\n"
                continue
            # Sentinel emitted by the engine when a web search is executing.
            if token.startswith(_SEARCH_PREFIX):
                query = token[len(_SEARCH_PREFIX):]
                payload = json.dumps({"searching": query})
            elif token.startswith(engine.THINKING):
                payload = json.dumps({"thinking": token[len(engine.THINKING):]})
            else:
                payload = json.dumps({"token": token})
            yield f"data: {payload}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


def _exit_with_desktop_app() -> None:
    """Shut down when the desktop app closes, so the model doesn't stay on the GPU.

    The app holds the other end of our stdin pipe, which breaks when it exits or
    crashes. Peeking avoids a blocking read, which can deadlock DLL loading.
    """
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    import ctypes
    import msvcrt
    import threading
    import time
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.PeekNamedPipe.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    ]
    try:
        handle = msvcrt.get_osfhandle(0)
    except OSError:
        return

    def watch() -> None:
        while True:
            if not kernel32.PeekNamedPipe(handle, None, 0, None, None, None):
                if ctypes.get_last_error() == 109:  # ERROR_BROKEN_PIPE
                    os._exit(0)
                return  # stdin isn't a pipe: started by hand, not by the app
            time.sleep(0.5)

    threading.Thread(target=watch, daemon=True).start()


def main() -> None:
    _exit_with_desktop_app()
    print(f"Starting sidecar on {HOST}:{PORT}", file=sys.stderr)
    if MODEL_PATH:
        print(f"Model path: {MODEL_PATH}", file=sys.stderr)
    uvicorn.run(app, host=HOST, port=PORT, log_level="info", access_log=False)


if __name__ == "__main__":
    main()
