"""Voice: runs voice.py (speech to text and reading aloud) as its own program and passes its events on.

It has its own Python in ~/.juno/voice, because its libraries would make this sidecar slow
to start. It starts on first use and closes when unused, since it needs up to 1.8 GB of
memory and 0.5 GB of the graphics card. main.py protects these routes with the app's token.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import subprocess
import sys
import threading
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agent import manager
from llama_server import kill_with_parent
from voice_talk import Talk

VOICE = Path.home() / ".juno" / "voice"
COMMAND = [str(VOICE / "env" / "Scripts" / "python.exe"), str(VOICE / "voice.py"), "--serve", "--threads", "6"]
UNUSED_SECONDS = 10 * 60
_KEEP_ALIVE = 3  # seconds; also how soon a closed window is noticed

_SUPERTONIC = [f"{kind}{n}" for kind in "FM" for n in range(1, 6)]  # these can laugh, sigh and breathe
_KOKORO = ["bf_emma"]

router = APIRouter(prefix="/voice")


class Settings(BaseModel):
    voice: str = "F4"
    speed: float = Field(1.05, ge=0.8, le=1.4)
    sounds: bool = True  # now and then a laugh, a sigh or a breath


def voices() -> list[str]:
    """The voices that are on this PC."""
    models = VOICE / "models"
    return [v for v in _SUPERTONIC if (models / "supertonic" / "voice_styles" / f"{v}.json").is_file()] + (
        _KOKORO if (models / "kokoro" / "kokoro-v1.0.onnx").is_file() else [])


def load_settings() -> Settings:
    try:
        settings = Settings.model_validate_json((VOICE / "settings.json").read_text("utf-8"))
    except (OSError, ValueError):
        settings = Settings()
    here = voices()
    if here and settings.voice not in here:
        settings.voice = here[0]
    return settings


def sounds() -> bool:
    """Whether the agent may write laughs and sighs in a spoken conversation."""
    settings = load_settings()
    return settings.sounds and settings.voice in _SUPERTONIC


class Order(BaseModel):
    do: Literal["start", "stop", "cancel", "say", "say_end", "hush"]
    text: str = ""


class TalkOrder(BaseModel):
    do: Literal["tap", "stop", "end", "fresh"]


def installed() -> bool:
    return all(Path(p).is_file() for p in COMMAND[:2])


class VoiceProcess:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._job = None
        self._unused: threading.Timer | None = None
        self.listeners: set[Callable[[dict], None]] = set()
        self.talk: Talk | None = None

    def _tell(self, event: dict) -> None:
        if self.talk and self.talk.on_voice(event):
            return
        self.show(event)

    def show(self, event: dict) -> None:
        for listener in list(self.listeners):
            listener(event)

    def order(self, order: dict, start: bool = True) -> None:
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                if not start:
                    return
                self._start()
                self._write(self._set())
            self._wait_for_use(False)
            self._write(order)

    @staticmethod
    def _set() -> dict:
        return {"do": "set", **load_settings().model_dump(include={"voice", "speed"})}

    def settings_changed(self) -> None:
        with self._lock:
            if self._process and self._process.poll() is None:
                self._write(self._set())

    def _write(self, order: dict) -> None:
        try:
            self._process.stdin.write((json.dumps(order) + "\n").encode())
            self._process.stdin.flush()
        except OSError:
            pass  # it stopped; _read reports that

    def _start(self) -> None:
        env = {k: v for k, v in os.environ.items() if k not in ("JUNO_TOKEN", "PYTHONHOME", "PYTHONPATH")}
        frozen = sys.platform == "win32" and getattr(sys, "frozen", False)
        if frozen:  # or it would load this program's libraries instead of its own
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:
            with open(VOICE / "voice.log", "wb") as log:  # technical errors only, never what was said
                self._process = subprocess.Popen(
                    COMMAND, cwd=VOICE, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        finally:
            if frozen:
                ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)
        self._job = kill_with_parent(self._process)
        threading.Thread(target=self._read, args=(self._process,), daemon=True).start()

    def _read(self, process: subprocess.Popen) -> None:
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("event") == "idle":
                self._wait_for_use(True)
            self._tell(event)
        if process.wait():
            self._tell({"event": "error", "message": "Voice stopped unexpectedly. Try again."})
        self._tell({"event": "idle"})

    def _wait_for_use(self, on: bool) -> None:
        """Closes the program when nobody has used it for a while."""
        if self._unused:
            self._unused.cancel()
            self._unused = None
        if on:
            self._unused = threading.Timer(UNUSED_SECONDS, self.close)
            self._unused.daemon = True
            self._unused.start()

    def close(self) -> None:
        with self._lock:
            if self._process and self._process.poll() is None:
                self._write({"do": "close"})


voice = VoiceProcess()
talk = voice.talk = Talk(voice.order, manager, voice.show)
manager.listener = talk.on_agent
manager.voice_sounds = sounds


@router.get("/settings")
def get_settings() -> dict:
    return {**load_settings().model_dump(), "voices": voices(), "with_sounds": _SUPERTONIC}


@router.put("/settings")
def put_settings(body: Settings) -> dict:
    if body.voice not in voices():
        raise HTTPException(400, "That voice isn't on this PC.")
    new = VOICE / "settings.json.new"
    new.write_text(body.model_dump_json(), "utf-8")
    new.replace(VOICE / "settings.json")
    voice.settings_changed()
    return get_settings()


@router.post("")
def order(body: Order) -> dict:
    if not installed():
        raise HTTPException(503, "Voice isn't installed.")
    try:
        # Only a new action starts the program, not the tail of one it already dropped.
        voice.order(body.model_dump(exclude_defaults=True), start=body.do in ("start", "say"))
    except OSError as exc:
        raise HTTPException(500, "Voice couldn't start.") from exc
    return {"ok": True}


@router.post("/talk")
def talking(body: TalkOrder) -> dict:
    if not installed():
        raise HTTPException(503, "Voice isn't installed.")
    if body.do == "tap" and not manager.state()["usable"]:
        raise HTTPException(409, "Wait until the model is ready.")
    try:
        getattr(talk, body.do)()
    except OSError as exc:
        talk.end()
        raise HTTPException(500, "Voice couldn't start.") from exc
    return talk.state()


@router.get("/events")
async def events() -> StreamingResponse:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict] = asyncio.Queue()

    def listener(event: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    async def stream() -> AsyncGenerator[str, None]:
        voice.listeners.add(listener)
        try:
            yield ": connected\n\n"
            yield f"data: {json.dumps(talk.state())}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), _KEEP_ALIVE)
                    yield f"data: {json.dumps(event)}\n\n"
                except TimeoutError:
                    yield ": still here\n\n"
        finally:
            voice.listeners.discard(listener)
            if not voice.listeners:  # the window is gone: never leave the mic on
                talk.end()
                voice.order({"do": "cancel"}, start=False)
                voice.order({"do": "hush"}, start=False)
                voice.order({"do": "say_end"}, start=False)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
