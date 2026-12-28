"""Voice: runs voice.py (speech to text and reading aloud) as its own program and passes its events on.

It has its own Python in ~/.juno/voice, because its libraries would make this sidecar slow
to start. It starts on first use and closes when unused, since it needs up to 1.8 GB of
memory and 0.5 GB of the graphics card. main.py protects these routes with the app's token.
"""

from __future__ import annotations

import asyncio
import base64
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
from pydantic import BaseModel, Field, ValidationError, field_validator

from agent import manager
from hotkeys import Hotkeys, parse
from llama_server import kill_with_parent
from voice_talk import Talk, summary

VOICE = Path.home() / ".juno" / "voice"
COMMAND = [str(VOICE / "env" / "Scripts" / "python.exe"), str(VOICE / "voice.py"), "--serve", "--threads", "6"]
UNUSED_SECONDS = 10 * 60
_KEEP_ALIVE = 3  # seconds; also how soon a closed window is noticed

_VOICES = [f"{kind}{n}" for kind in "FM" for n in range(1, 6)]
LONG_TASK = 60  # seconds of work on the latest message after which the end of a task is worth saying out loud

router = APIRouter(prefix="/voice")


class Settings(BaseModel):
    voice: str = "F4"
    speed: float = Field(1.05, ge=0.8, le=1.4)
    flow: bool = False  # free flow: the mic stays open while Juno works and talks, so you can talk over it
    wake: bool = False  # the mic is always open, to hear "Juno"
    updates: bool = True  # says so when a long task ends
    talk_key: str = "ctrl+alt+j"
    stop_key: str = "ctrl+alt+k"

    @field_validator("talk_key", "stop_key")
    @classmethod
    def _key(cls, keys: str) -> str:
        parse(keys)
        return keys.lower()


def voices() -> list[str]:
    """The voices that are on this PC."""
    models = VOICE / "models"
    return [v for v in _VOICES if (models / "supertonic" / "voice_styles" / f"{v}.json").is_file()]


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
    """Whether the agent may write laughs and sighs: these voices can make them."""
    return bool(voices())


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
        self.far_line: Callable[[dict], None] | None = None  # that device's listener, which isn't a window here
        self.far_ear: Callable[[int, bytes], None] | None = None  # plays Juno's voice on another device

    def _tell(self, event: dict) -> None:
        if self.talk and self.talk.on_voice(event):
            return
        self.show(event)

    def windows(self) -> bool:
        return bool(self.listeners - {self.far_line})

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

    def feed(self, pcm: bytes) -> None:
        """What another device's mic hears, while a conversation is held there."""
        if self.talk and self.talk.far and self.talk.phase in ("starting", "listening"):
            with self._lock:
                if self._process and self._process.poll() is None:
                    self._write({"do": "feed", "pcm": base64.b64encode(pcm).decode()})

    def _set(self) -> dict:
        """What to use from now on. Its name only counts while the window is there."""
        settings = load_settings()
        return {"do": "set", "voice": settings.voice, "speed": settings.speed, "wake": settings.wake and self.windows()}

    def settings_changed(self) -> None:
        """Also when the window opens or closes, or the program has ended."""
        with self._lock:
            order = self._set()
            if self._process and self._process.poll() is None:
                self._write(order)
                if not order["wake"] and not self._unused:
                    self._wait_for_use(True)
            elif order["wake"] and installed():
                try:
                    self._start()
                    self._write(order)
                except OSError as exc:
                    print(f"The wake word isn't on: {exc!r}", file=sys.stderr)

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
            if event.get("event") == "sound":
                if ear := self.far_ear:
                    ear(int(event["rate"]), base64.b64decode(event["pcm"]))
                continue
            if event.get("event") == "idle":
                self._wait_for_use(True)
            self._tell(event)
        failed = process.wait()
        if failed:
            self._tell({"event": "error", "message": "Voice stopped unexpectedly. Try again."})
        self._tell({"event": "idle"})
        # It closed because nobody talked for a while, which frees the graphics card. It can
        # still wait for its name.
        again = threading.Timer(30 if failed else 0.2, self.settings_changed)
        again.daemon = True
        again.start()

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
talk = voice.talk = Talk(voice.order, manager, voice.show, lambda: load_settings().flow, lambda: manager.state()["usable"], lambda: load_settings().wake)
hotkeys = Hotkeys()


def _on_agent(run: str, kind: str, text: str = "") -> None:
    mine = run == talk.run and talk.phase != "off"
    talk.on_agent(run, kind, text)
    if mine or kind not in ("done", "ask") or not installed() or not load_settings().updates:
        return
    data = manager.runs[run].data if run in manager.runs else {}
    if kind == "ask":
        talk.announce("A task needs your OK. It's on the screen.", run=run)
    elif (data.get("finished") or 0) - (data.get("working_since") or data.get("started") or 0) >= LONG_TASK and (words := summary(data)):
        talk.announce(words, run=run)


def _on_reminder(item: dict, late: bool) -> None:
    if installed():
        talk.announce(f"{'This reminder is late, because Juno was closed' if late else 'Reminder'}: {item['text']}.", soon=True)


def _talk_key() -> None:
    if not installed():
        return
    try:
        if talk.phase == "off" and not manager.state()["usable"]:
            talk.announce("One moment, the model is still loading.")
        else:
            talk.tap()
    except OSError:
        talk.end()


def use_hotkeys() -> None:
    settings = load_settings()
    hotkeys.use({"talk_key": (settings.talk_key, _talk_key), "stop_key": (settings.stop_key, talk.halt)})


manager.listener = _on_agent
manager.voice_sounds = sounds
manager.talking = lambda: talk.phase != "off"
manager.reminders.tell = _on_reminder


@router.get("/settings")
def get_settings() -> dict:
    return {**load_settings().model_dump(), "voices": voices(), "keys_taken": hotkeys.refused}


@router.put("/settings")
def put_settings(body: dict) -> dict:
    """Only what changes needs to be sent."""
    old = load_settings()
    try:
        settings = Settings.model_validate({**old.model_dump(), **body})
    except ValidationError as exc:
        raise HTTPException(400, str(exc.errors()[0]["msg"]).removeprefix("Value error, ")) from exc
    if settings.voice not in voices():
        raise HTTPException(400, "That voice isn't on this PC.")
    if settings.talk_key and settings.talk_key == settings.stop_key:
        raise HTTPException(400, "Choose two different keys.")
    new = VOICE / "settings.json.new"
    new.write_text(settings.model_dump_json(), "utf-8")
    new.replace(VOICE / "settings.json")
    voice.settings_changed()
    if settings.wake != old.wake:
        voice.show(talk.state())
    if (settings.talk_key, settings.stop_key) != (old.talk_key, old.stop_key):
        use_hotkeys()
    if settings.flow != old.flow:
        talk.flow_changed()
    return get_settings()


@router.post("")
def order(body: Order) -> dict:
    if not installed():
        raise HTTPException(503, "Voice isn't installed.")
    if talk.phase != "off":  # one mic and one voice: the chat waits or takes over
        if body.do != "start":
            return {"ok": True}
        talk.end()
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
        loop.run_in_executor(None, voice.settings_changed)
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
            if not voice.windows() and not talk.far:  # the window is gone: never leave the mic on
                voice.settings_changed()
                talk.end()
                voice.order({"do": "cancel"}, start=False)
                voice.order({"do": "hush"}, start=False)
                voice.order({"do": "say_end"}, start=False)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
