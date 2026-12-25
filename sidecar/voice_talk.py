"""A spoken conversation with the agent: listen, let the agent work, read its words aloud, listen again.

It runs here and not in the window, so it carries on while the agent has other apps in front.
Every conversation is one agent task, and shows up in the Agent tab like any other.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable

WAIT = 30  # seconds to wait for the first word
PAUSE = 1.2  # seconds of quiet that end your turn
QUIET_ENDS = 2  # this many times without a word, and the mic goes off
_GOODBYES = {"goodbye", "bye", "bye bye", "goodbye juno", "bye juno", "stop listening", "end conversation", "end the conversation"}
_YES = re.compile(r"(oh |um |uh |well )?(yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|please do|send it|delete it|confirm|correct)\b")
_NOT_YES = re.compile(r"\b(no|nope|not|dont|wait|stop|cancel|but|actually|instead|change|except|only|never|hold|different|wrong)\b")


def means_yes(text: str) -> bool:
    """Only a clear yes with nothing against it."""
    words = re.sub(r"[^a-z ]", "", text.lower().replace("-", " ")).strip()
    return bool(_YES.match(words)) and not _NOT_YES.search(words)


class Talk:
    """Phases: off, starting, listening, writing (speech to text), working, speaking."""

    def __init__(self, order: Callable[..., None], manager, tell: Callable[[dict], None]) -> None:
        self._order, self._manager, self._tell_window = order, manager, tell
        self._lock = threading.RLock()
        self.phase, self.run, self.heard, self.note = "off", "", "", ""
        self._live = False  # the agent is working on what was said
        self._muted = False  # the user interrupted, so the rest of that answer isn't read
        self._reading = ""  # "" | "open" (more words may come) | "ending"
        self._next = ""  # words for after the reading that is ending
        self._next_ended = False
        self._question = ""  # the step that waits for a spoken yes or no
        self._quiet = 0
        self._skip_idle = False

    def state(self) -> dict:
        return {"event": "talk", "phase": self.phase, "run": self.run, "heard": self.heard, "note": self.note}

    def _show(self, phase: str | None = None) -> None:
        self.phase = phase or self.phase
        self._tell_window(self.state())

    # ── what the user can press ───────────────────────────────────────

    def tap(self) -> None:
        """The big mic: starts, finishes what is being said, or interrupts Juno to say something."""
        with self._lock:
            if self.phase == "listening":
                self._order({"do": "stop"})
            elif self.phase not in ("starting", "writing"):
                self._quiet, self.note = 0, ""
                self._muted = True
                self._listen()

    def stop(self) -> None:
        """Stops the task and the reading, then listens again."""
        with self._lock:
            if self.phase not in ("working", "speaking"):
                return
            self._muted, reading = True, self._reading
            self._next = ""
            if reading:
                self._reading = "ending"
                self._order({"do": "hush"})
                self._order({"do": "say_end"})
            if self._live:
                self._manager.stop(self.run)
            elif not reading:
                self._listen()

    def end(self, note: str = "") -> None:
        """Mic and voice off. A task that is still working carries on in the Agent tab."""
        with self._lock:
            if self.phase == "off":
                return
            self._reading, self._next, self._skip_idle, self.note = "", "", False, note
            self._show("off")
            for do in ("cancel", "hush", "say_end"):
                self._order({"do": do}, start=False)

    def fresh(self) -> None:
        """Forgets the conversation, so the next words start a new one."""
        with self._lock:
            self.run, self.heard, self.note, self._live, self._question = "", "", "", False, ""
            if self.phase in ("working", "speaking"):
                self._muted = True
                self._listen()
            else:
                self._show()

    # ── what the voice program reports ────────────────────────────────

    def on_voice(self, event: dict) -> bool:
        """True when the event belongs to the conversation and not to the chat's own mic."""
        with self._lock:
            kind = event.get("event")
            if self.phase == "off" or kind in ("level", "ready"):
                return False
            if kind == "listening":
                self._show("listening")
            elif kind == "transcribing":
                self._show("writing")
            elif kind == "speaking":
                if self._reading:
                    self._show("speaking")
            elif kind == "text":
                self._skip_idle = True
                self._say_to_agent(event.get("text", ""))
            elif kind == "error":
                self.end(event.get("message", "Voice stopped working. Try again."))
            elif kind == "idle":
                self._on_idle()
            return True

    def _on_idle(self) -> None:
        if self._skip_idle:  # the end of the recording that just became text
            self._skip_idle = False
        elif self.phase in ("listening", "writing"):  # nobody said anything
            self._quiet += 1
            if self._live and not self._question:
                self._muted = False
                self._show("working")
            elif self._quiet >= QUIET_ENDS:
                self.end("I turned the mic off because it was quiet. Press it to go on.")
            else:
                self._listen()
        elif self._reading:
            self._reading = ""
            words, ended = self._next, self._next_ended
            self._next = ""
            if words:
                self._say(words)
                if ended or not self._live:
                    self._say_end()
            elif self._live and not self._question:
                self._show("working")
            else:
                self._listen()

    def _listen(self) -> None:
        if self._reading == "open":
            self._order({"do": "say_end"})
        self._reading, self._next, self._skip_idle = "", "", False
        self._show("starting")
        self._order({"do": "start", "wait": WAIT, "pause": PAUSE, "answer": True})  # also ends any reading

    def _say_to_agent(self, text: str) -> None:
        self.heard, self.note, self._quiet, self._muted = text, "", 0, False
        if self._question:
            question, self._question = self._question, ""
            yes = means_yes(text)
            self._manager.decide(question, "allow" if yes else "deny", "" if yes else text)
            self._show("working")
            return
        if re.sub(r"[^a-z ]", "", text.lower()).strip() in _GOODBYES:
            self.end()
            return
        try:
            if self.run in self._manager.runs:
                self._manager.reply(self.run, text)
            else:
                self.run = self._manager.add(text, voice=True)["id"]
            self._live = True
        except (ValueError, KeyError, OSError) as exc:
            self.note = str(exc)
            if not self._live:
                self.end(self.note)
                return
        self._show("working")

    # ── what the agent reports ────────────────────────────────────────

    def on_agent(self, run: str, kind: str, text: str = "") -> None:
        with self._lock:
            if run != self.run:
                return
            if kind == "done":
                self._live, self._question = False, ""
            elif kind == "ask":
                approval, _, question = text.partition("\n")
                self._question = approval if question else ""  # the rest is only answered on the screen
                text = question or "I need your OK on the screen."
            elif kind == "answered" and self._question:  # with the buttons
                self._question = ""
                if self.phase in ("starting", "listening"):
                    self._skip_idle, self._muted = True, False
                    self._order({"do": "cancel"})
                    self._show("working")
            if self.phase not in ("working", "speaking"):
                return
            if kind == "text":
                self._say(text)
            elif kind == "text_end":
                self._say_end()
            elif kind == "ask":
                self._muted = False
                self._say("\n" + text)
                self._say_end()
            elif kind == "done":
                if text:
                    self.note = text
                    self._say(text)
                self._say_end()
                if not self._reading:
                    self._listen()

    def _say(self, words: str) -> None:
        if self._muted:
            return
        if self._reading == "ending":  # new words would cut it short
            self._next += words
            self._next_ended = False
            return
        self._reading = "open"
        self._order({"do": "say", "text": words})

    def _say_end(self) -> None:
        if self._reading == "open":
            self._reading = "ending"
            self._order({"do": "say_end"})
        elif self._next and not self._next_ended:
            self._next += "\n"
            self._next_ended = True
