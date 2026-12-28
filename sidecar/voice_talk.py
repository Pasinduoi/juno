"""A spoken conversation with the agent: listen, let the agent work, read its words aloud, listen again.

It runs here and not in the window, so it carries on while the agent has other apps in front.
Every conversation is one agent task, and shows up in the Agent tab like any other.

With free flow on, the mic also stays open while Juno works or talks ("guard"), so you can
talk over it. With free flow off, the mic is open on your turn, and while Juno talks only to
hear "Juno, stop". That ends everything: the voice, the task and the conversation.

With the wake word on, voice.py waits for "Juno" while no conversation is going on. It reports
"waking" as soon as it hears the name and "woken" with the rest of the sentence. It also waits for
it while the agent works without talking, so "Juno, stop" and "Juno, also do this" work then too.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable

WAIT = 30  # seconds to wait for the first word
PAUSE = 1.2  # seconds of quiet that end your turn
QUIET_ENDS = 2  # this many times without a word, and the mic goes off
# Said on their own, or together and with small words around them, these end the conversation.
_ENDS = re.compile(r"""\b(?:
    good\ ?bye|bye(?:\ bye)?|good\ ?night|see\ (?:you|ya)|(?:talk|speak)\ to\ you|(?:talk|speak|catch\ you)\ (?:later|soon|tomorrow)
    |thats\ (?:all|it|enough|everything)|(?:that\ will|thatll|that\ would|thatd)\ be\ all|(?:im|i\ am|we\ are|were|all)\ (?:done|finished|good|sorted|set)
    |nothing\ (?:else|more)|no\ more|(?:i\ )?(?:dont|do\ not)\ need\ (?:anything(?:\ else)?|you)(?:\ any\ ?more)?
    |(?:stop|quit)\ (?:listening|responding|replying|answering)|dont\ (?:reply|respond|answer)|no\ need\ to\ (?:reply|respond|answer)
    |(?:lets\ )?(?:end|stop|finish|close)\ (?:the\ |this\ |our\ )?(?:conversation|chat)|(?:conversation|chat)\ over|over\ and\ out
    |go\ (?:away|to\ sleep|back\ to\ sleep)|leave\ me\ (?:alone|be)|you\ can\ (?:go|stop|rest|sleep)(?:\ now)?|never\ ?mind|forget\ (?:it|about\ it)
    |thank\ you|thanks|cheers|ta)\b""", re.VERBOSE)
_SMALL_TALK = set("juno ok okay so right alright well no nope yeah yep yes oh um uh and then now for from me us you i think really just actually please "
                  "very much a lot lots ever great cool nice perfect brilliant lovely later today tonight tomorrow soon mate love again with there here the moment time being "
                  "have good day evening night one".split())
_CANCEL = re.compile(r"\b(never ?mind|forget (it|about it))\b")
_THANKS = re.compile(r"\b(thank you|thanks|cheers|ta)\b")
_PARTING = re.compile(r"\b(good ?bye|bye|(stop|quit) (listening|responding|replying|answering)|(end|close) (the |this |our )?(conversation|chat))\b")
# Nothing but these: stop. "Stop the music" is for the agent.
_HUSH = re.compile(r"(?=.*\b(?:stop|stopped|quiet|shut up)\b)(?:(?:hey|ok|okay|oi|no|please|just|now|juno|stop|stopped|be|quiet|shut up"
                   r"|talking|working|it|that|everything|the task|right now|can you|thanks|thank you)(?: |$))+")
_YES = re.compile(r"(oh |um |uh |well )?(yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|please do|send it|delete it|confirm|correct)\b")
_NOT_YES = re.compile(r"\b(no|nope|not|dont|wait|stop|cancel|but|actually|instead|change|except|only|never|hold|different|wrong)\b")


def means_yes(text: str) -> bool:
    """Only a clear yes with nothing against it."""
    words = re.sub(r"[^a-z ]", "", text.lower().replace("-", " ")).strip()
    return bool(_YES.match(words)) and not _NOT_YES.search(words)


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z ]", "", text.lower().replace("-", " ").replace(",", " ").replace(".", " ")).split())


def means_stop(text: str) -> bool:
    return bool(_HUSH.fullmatch(_plain(text)))


def means_end(text: str) -> bool:
    """Only words for being finished: "ok thanks, that's all for now". Anything more is for the agent."""
    words = _plain(text)
    rest, found = _ENDS.subn(" ", words)
    return bool(found) and all(w in _SMALL_TALK for w in rest.split())


def summary(data: dict) -> str:
    """What to say about a task that ended while nobody was talking with it, if anything."""
    if data.get("status") not in ("done", "failed"):
        return ""
    if data["status"] == "failed":
        return "A task didn't work out. It's in the Agent tab."
    text = re.sub(r"```.*?(```|$)|[*_`#>|]", " ", data.get("result") or "", flags=re.S)
    text = re.sub(r"\s+", " ", text).strip()
    short = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if short and len(short) + len(sentence) > 200:
            break
        short = f"{short} {sentence}".strip()
    return short[:300].strip() or "That's done."


class Talk:
    """Phases: off, starting, listening, writing (speech to text), working, speaking."""

    def __init__(self, order: Callable[..., None], manager, tell: Callable[[dict], None],
                 flow: Callable[[], bool] = lambda: False, usable: Callable[[], bool] = lambda: True,
                 waits: Callable[[], bool] = lambda: False) -> None:
        self._manager, self._tell_window = manager, tell
        # A conversation from another device uses that device's mic and speaker, never this PC's.
        self.far = False
        self._was_far = False  # Juno was last used from there, so what comes later belongs there too
        self._far_news = False  # ...and is being said there now
        self.away = ""  # the device that is connected, and whether it watches the screen; this PC's window shows it
        self._order = lambda o, start=True: order({**o, "far": True} if self.far and o["do"] in ("start", "say", "cancel") else o, start=start)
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
        self._flow = flow
        self._hearing = False  # free flow: you are talking over it, or it seems so
        self._writing = False  # the agent is in the middle of a sentence
        self._mute_rest = False  # ...that you talked over, so it isn't read
        self._asked = False  # the mic was opened for the answer to its question
        self._news: list[str] = []  # waits for a moment when nobody is talking
        self._soon: list[str] = []  # reminders: also said while the agent works, only never through a sentence
        self._began = False  # the user has begun to say something
        self._waits = waits  # whether it listens for its name, so the window has the small Juno ready
        self._chat_voice = False  # the chat is using the voice program
        self._waking = False  # its name was heard, and the rest of the sentence is coming
        self._usable = usable
        self._ending = False  # the agent took the last words as the end of the conversation

    def state(self) -> dict:
        return {"event": "talk", "phase": self.phase, "run": self.run, "heard": self.heard, "note": self.note, "wake": self._waits(), "far": self.far, "away": self.away}

    def _show(self, phase: str | None = None) -> None:
        self.phase = phase or self.phase
        self._tell_window(self.state())

    # ── what the user can press ───────────────────────────────────────

    def tap(self, far: bool = False) -> None:
        """The big mic: starts, finishes what is being said, or interrupts Juno to say something."""
        with self._lock:
            self._was_far = far
            if far != self.far:
                self.end()  # it goes on where you are now
                self.far = far
            if self.phase == "listening":
                if not self._hearing and not self._waking:
                    self._order({"do": "stop"})
            elif self.phase == "off" and self._chat_voice:
                self._order({"do": "cancel"})
                self._chat_voice = False
                self._start_turn()
            elif self.phase not in ("starting", "writing"):
                self._start_turn()

    def _start_turn(self) -> None:
        self._quiet, self.note = 0, ""
        self._muted, self._ending = True, False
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
            self._hearing = self._waking = self._ending = False
            self.phase, self.far = "off", False
            for do in ("cancel", "hush", "say_end"):
                self._order({"do": do}, start=False)
            self._show()
            self._manager.drop_prepared()
            self._tell_news()

    def visitor(self, text: str) -> None:
        with self._lock:
            if text != self.away:
                self.away = text
                self._show()

    def leave(self) -> None:
        """The other device is gone."""
        with self._lock:
            if self.far:
                self.end()

    def typed(self, text: str) -> None:
        """Written on another device instead of said."""
        with self._lock:
            text = text.strip()
            if not text:
                return
            self._was_far = True
            if self.phase != "off":
                if self.phase in ("starting", "listening", "writing"):
                    self._skip_idle = True
                    self._order({"do": "cancel"})
                elif self._reading:
                    self._reading, self._next = "ending", ""
                    self._order({"do": "hush"})
                    self._order({"do": "say_end"})
                self._say_to_agent(text)
            elif means_stop(text):
                self.halt()
            else:
                if self.run in self._manager.runs:
                    self._manager.reply(self.run, text)
                else:
                    self.run = self._manager.add(text)["id"]
                self._live, self.heard, self.note = True, text, ""
                self._show()

    def halt(self) -> None:
        """The stop key and "Juno, stop": silence, mic off, and the task of this conversation stops too."""
        with self._lock:
            live, self._news, self._soon = self._live, [], []
            if self.phase == "off":
                self._order({"do": "hush"}, start=False)
                self._order({"do": "say_end"}, start=False)
            else:
                self.end()
            if live:
                self._manager.stop(self.run)

    def flow_changed(self) -> None:
        """The switch was used in the middle of a conversation."""
        with self._lock:
            if self.phase in ("working", "speaking"):
                self._order({"do": "guard_off"}, start=False)
                self._guard()
                if self._reading:
                    self._guard_stop()

    def announce(self, text: str, soon: bool = False, run: str = "") -> None:
        """Says something that isn't part of a conversation, once nobody is talking. `soon` doesn't
        wait for the end of a conversation, or for the agent to finish its work."""
        with self._lock:
            if run and run == self.run and self._was_far and not self.away:
                return  # asked for on a device that is gone: it is on its page, and never read out in the room here
            (self._soon if soon else self._news).append(text)
            self._tell_news()
            self._interject()

    def _interject(self) -> None:
        """Says a reminder in the middle of a conversation, when neither of you is saying something."""
        if not self._soon or self._hearing or self._waking or self._ending or self._reading or self._chat_voice:
            return
        if self.phase == "listening" and not self._began:  # your turn, but you haven't begun: it listens again after this
            self._skip_idle = True
            self._order({"do": "cancel"})
            self._show("working")
        if self.phase == "working":
            text, self._soon = "\n".join(self._soon), []
            self._guard_stop()
            self._reading = "ending"  # what the agent says meanwhile comes after it
            self._order({"do": "say", "text": text + "\n"})
            self._order({"do": "say_end"})

    def _tell_news(self) -> None:
        if (self._news or self._soon) and self.phase == "off" and not self._chat_voice:
            text, self._news, self._soon = "\n".join([*self._soon, *self._news]), [], []
            self._far_news = self._was_far and self.away != ""
            self._order({"do": "say", "text": text + "\n", **({"far": True} if self._far_news else {})})
            self._order({"do": "say_end"})

    def fresh(self) -> None:
        """Forgets the conversation, so the next words start a new one."""
        with self._lock:
            self.run, self.heard, self.note, self._live, self._question = "", "", "", False, ""
            if self.phase in ("working", "speaking"):
                self._muted = True
                self._listen()
            else:
                self._show()
                if self.phase != "off":
                    self._manager.prepare("")

    # ── what the voice program reports ────────────────────────────────

    def on_voice(self, event: dict) -> bool:
        """True when the event belongs to the conversation and not to the chat's own mic."""
        if event.get("event") in ("level", "ready", "mood"):
            return False
        with self._lock:
            mine = self._on_voice(event)
            self._interject()
            return mine

    def _on_voice(self, event: dict) -> bool:
        kind = event.get("event")
        if kind == "waking":
            if self.phase == "working":  # it goes on working; what you say is added, or stops it
                self._waking = True
            elif self.phase == "off" and not self._chat_voice:
                if self._usable():
                    self._was_far = False
                    self._waking, self._quiet, self.note = True, 0, ""
                    self._show("listening")
                    self._manager.prepare(self.run)
                else:
                    self._order({"do": "cancel"})
                    self.announce("One moment, the model is still loading.")
            return True
        if kind == "blurred":  # "Juno, stop" as one word: that only counts while there is something to stop
            if self._waking and self._live:
                self.halt()
            return True
        if kind == "woken":
            if self._waking:
                self._waking = False
                if self.phase in ("off", "starting", "working", "writing", "speaking"):
                    self._called_while_busy(event.get("text", "") if event.get("called") else "")
                    return True
                self._woken(event.get("called", False), event.get("text", ""))
            return True
        if self.phase == "off":
            if kind in ("listening", "transcribing", "speaking"):
                self._chat_voice = True
            elif kind == "idle":
                self._chat_voice = False
                if self._far_news:  # this PC may listen for its name again
                    self._far_news = False
                    self._order({"do": "cancel"}, start=False)
                self._tell_news()
            return kind in ("hearing", "resume", "said", "began")
        if kind == "began":
            self._began = True
        elif kind == "listening":
            self._began = False
            self._show("listening")
        elif kind == "transcribing":
            self._show("writing")
        elif kind == "speaking":
            if self._reading:
                self._show("speaking")
        elif kind == "hearing":
            self._hearing = True
            self._show("listening")
        elif kind == "resume":
            self._hearing = False
            self._after_nothing()
        elif kind == "said":
            self._hearing = False
            self._talked_over(event.get("text", ""), event.get("over", ""))
        elif kind == "text":
            self._skip_idle = True
            self._say_to_agent(event.get("text", ""))
        elif kind == "error":
            self.end(event.get("message", "Voice stopped working. Try again."))
        elif kind == "idle":
            self._on_idle()
        return True

    def _called_while_busy(self, text: str) -> None:
        if means_stop(text):
            self.halt()
        elif text and self.phase == "working":
            self._say_to_agent(text)

    def _woken(self, called: bool, text: str) -> None:
        if not called:
            self.end()
        elif text:
            self._muted = self._live
            self._say_to_agent(text)
        else:
            self._start_turn()

    def _after_nothing(self) -> None:
        """It sounded as if you were talking, but you weren't: go on where it was."""
        if self._reading:
            self._show("speaking")
        elif self._live:
            self._show("working")
        else:
            self._next_turn()

    def _talked_over(self, text: str, over: str) -> None:
        if self._reading:  # the voice program is already quiet; its "idle" comes next
            self._reading, self._next = "ending", ""
            self._order({"do": "hush"})
            self._order({"do": "say_end"})
        self._say_to_agent(text, over)

    def _next_turn(self) -> None:
        """Juno has finished: first any news, then it's your turn."""
        if self._ending:
            self.end()
        elif self._news:
            text, self._news, self._muted = "\n".join(self._news), [], False
            self._show("working")
            self._say(text + "\n")
            self._say_end()
        else:
            self._listen()

    def _on_idle(self) -> None:
        if self._skip_idle:  # the end of the recording that just became text
            self._skip_idle = False
        elif self._hearing:  # the reading ended just as you began to talk
            self._reading = ""
        elif self.phase in ("listening", "writing"):  # nobody said anything
            self._quiet += 1
            if self._live and not self._question:
                self._muted = False
                self._show("working")
                self._guard()
            elif self._news:
                self._next_turn()
            elif self._quiet >= QUIET_ENDS:
                self.end("I turned the mic off because it was quiet. Press it to go on.")
            else:
                self._listen()
        elif self._reading:
            self._reading = ""
            if self._soon and not self._ending:  # before what is next
                self._show("working")
                self._interject()
                return
            words, ended = self._next, self._next_ended
            self._next = ""
            if words:
                self._say(words)
                if ended or not self._live:
                    self._say_end()
            elif self._live and not self._question:
                if not self._flow():
                    self._order({"do": "guard_off"}, start=False)
                self._show("working")
            elif self._question:
                self._listen()
            else:
                self._next_turn()

    def _listen(self) -> None:
        if self._hearing:  # you are already talking
            return
        if self._reading == "open":
            self._order({"do": "say_end"})
        self._reading, self._next, self._skip_idle = "", "", False
        self._asked = bool(self._question)
        self._show("starting")
        self._order({"do": "start", "wait": WAIT, "pause": PAUSE, "answer": True})  # also ends any reading
        if not self._live:
            self._manager.prepare(self.run)  # gets ready while you talk

    def _guard(self) -> None:
        """Free flow only: keeps an ear open. Never while it asks for a yes, which it could hear from itself."""
        if self._flow() and not self._question and not self.far:
            self._order({"do": "guard", "pause": PAUSE})

    def _guard_stop(self) -> None:
        """Without free flow: while it talks, only "Juno, stop" is listened for."""
        if not self._flow() and not self._question and not self.far:
            self._order({"do": "guard", "stop_only": True})

    def _say_to_agent(self, text: str, over: str = "") -> None:
        self.heard, self.note, self._quiet = text, "", 0
        self._muted = self._mute_rest = self._writing
        self._ending = False
        if means_stop(text):
            self.halt()
            return
        if self._question and _PARTING.search(_plain(text)) and means_end(text):
            question, self._question = self._question, ""
            self._manager.decide(question, "deny", text)
            self.end()
            return
        if self._question:
            question, self._question = self._question, ""
            self._muted = False
            yes = self._asked and means_yes(text)  # not something said before the question was heard
            self._manager.decide(question, "allow" if yes else "deny", "" if yes else text)
            self._show("working")
            self._guard()
            return
        # While it still works, thanks alone is only polite, and "never mind" means the work too.
        polite = self._live and not means_end(_THANKS.sub(" ", _plain(text)))
        if means_end(text) and not polite and not self._taught(text):
            drop = self._live and _CANCEL.search(_plain(text))
            self.end()
            if drop:
                self._manager.stop(self.run)
            return
        try:
            if self.run in self._manager.runs:
                self._manager.reply(self.run, text, over)
            else:
                self.run = self._manager.add(text, voice=True)["id"]
            self._live = True
        except (ValueError, KeyError, OSError) as exc:
            self.note = str(exc)
            if not self._live:
                self.end(self.note)
                return
        self._show("working")
        self._guard()

    def _taught(self, text: str) -> bool:
        """The user may have given such words a meaning: "when I say good night, turn off the lamp"."""
        words = re.sub(r"^((ok|okay|hey|right|so) )*(juno )?|( juno| now| then)+$", "", _plain(text))
        try:
            return self._manager.memory.teaches(words)
        except Exception:  # noqa: BLE001 - without memory they are only a goodbye
            return False

    # ── what the agent reports ────────────────────────────────────────

    def on_agent(self, run: str, kind: str, text: str = "") -> None:
        with self._lock:
            if run == self.run:
                self._on_agent(kind, text)
                self._interject()

    def _on_agent(self, kind: str, text: str) -> None:
        if kind in ("text", "text_end", "done"):
            self._writing = kind == "text"
        if kind == "end":  # the agent understood that you are done; what it said is read first
            self._ending = True
            return
        if kind == "done":
            self._live, self._question = False, ""
        elif kind == "ask":
            approval, _, question = text.partition("\n")
            self._asked = False
            self._question = approval if question else ""  # the rest is only answered on the screen
            text = question or "I need your OK on the screen."
            if self._question and self._flow() and not self._hearing:
                self._order({"do": "guard_off"}, start=False)
        elif kind == "answered" and self._question:  # with the buttons
            self._question = ""
            if self.phase in ("starting", "listening"):
                self._skip_idle, self._muted = True, False
                self._order({"do": "cancel"})
                self._show("working")
                self._guard()
        if self.phase not in ("working", "speaking") and not self._hearing:
            return
        if self._mute_rest and kind == "text":
            return
        if self._mute_rest:
            self._muted = self._mute_rest = False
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
            if not self._reading and not self._hearing:
                self._next_turn()

    def _say(self, words: str) -> None:
        if self._muted:
            return
        if self._reading == "ending":  # new words would cut it short
            self._next += words
            self._next_ended = False
            return
        if not self._reading:
            self._guard_stop()  # first, so that it can tell its own voice from yours
        self._reading = "open"
        self._order({"do": "say", "text": words})

    def _say_end(self) -> None:
        if self._reading == "open":
            self._reading = "ending"
            self._order({"do": "say_end"})
        elif self._next and not self._next_ended:
            self._next += "\n"
            self._next_ended = True
