"""Voice for Juno: desktop mic to text, and replies read aloud. All on this PC.

As a program, which is how Juno runs it (one JSON object per line, UTF-8):

    python voice.py --serve [--models DIR] [--voice F4] [--threads 4]

    in:  {"do":"start"} {"do":"stop"} {"do":"cancel"} {"do":"hush"} {"do":"close"}
         {"do":"say","text":"..."} for each piece as it is written, then {"do":"say_end"}
         {"do":"set","voice":"F4","speed":1.05,"wake":false} from the next answer on; with
         "wake" it listens for "Juno" whenever it has nothing else to do
         {"do":"guard"} listens while it reads aloud, so you can talk over it; "start",
         "cancel" and {"do":"guard_off"} end that; with "stop_only":true it carries on through
         everything except "Juno, stop", which comes back as "said"
    out: {"event":"ready"|"listening"|"transcribing"|"nothing_heard"|"speaking"|"idle"}
         {"event":"level","value":0.4} {"event":"text","text":"..."} {"event":"error","message":"..."}
         {"event":"mood","value":"calm"|"bright"|"curious"|"laugh"|"sigh"} of what it is saying
         while guarding: {"event":"hearing"}, then {"event":"said","text":"...","over":"..."}
         ("over" is the sentence it was in the middle of) or {"event":"resume"} if it was nothing
         after its name: {"event":"waking"}, then {"event":"woken","called":true,"text":"..."}
         with the words after the name, if any; called is false if it was a mistake

It exits when stdin closes. Notes for debugging go to stderr, never to stdout, and
never include what was said. The mic is open only while listening, guarding or waiting
for its name, and sound is kept in memory only. Nothing is downloaded; DIR (default:
models, next to this file) must hold parakeet/ or whisper/, and supertonic/ or kokoro/.

Listening runs on the processor. Reading aloud runs on an NVIDIA card (about 0.5 GB)
when NVIDIA's files are here, which Unsloth Desktop brings, and else on the processor.
Voices F1-F5 and M1-M5 are Supertonic 3, which can also <laugh>, <sigh> and <breath>;
names like bf_emma are Kokoro.
"""
from __future__ import annotations

import base64
import json
import math
import os
import queue
import re
import sys
import threading
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

RATE = 16000          # what it listens at
WINDOW = 512          # samples per speech-detector step
PAUSE = 1.6           # seconds of quiet that end a recording
GIVE_UP = 8.0         # seconds to wait for the first word
LONGEST = 60.0
LEVEL_EVERY = 1 / 15   # seconds between level events
SPEECH = 0.5          # detector probability that counts as speech
LEAST_SPEECH = 0.25   # seconds; from less it would invent words
SPEED = 1.05
LONGEST_PIECE = 260    # characters prepared at once
QUIET_BEFORE, QUIET_AFTER = .04, .22   # seconds of silence kept around a sentence
AHEAD = .2             # seconds of sound handed to the speakers early, so none is ever missing
EARLY = .3             # seconds of its own voice the echo remover gets early, so a busy PC can't put them out of step
LEARN = 2.5            # seconds of its own voice it needs to hear before you can talk over it
HOLD_LAG = .35         # seconds until its own voice is really gone after it pauses
UNSURE = -.25         # how sure it has to be of a few words
GUESS = -.35          # real sentences score above -0.2, words made up from noise below -0.3
NOT_WORDS = {"mm", "mhm", "mmhmm", "hm", "hmm", "uh", "um", "uhhuh", "ah", "oh", "huh"}   # said while listening
SHORT_WORDS = {"stop", "wait", "no", "yes", "yeah", "yep", "nope", "okay", "ok", "juno", "heyjuno", "hey", "pause", "quiet", "enough",
               "holdon", "hangon", "waitwait", "stopstop", "nono", "junostop", "okaystop", "thatsenough", "nevermind", "thanks", "thankyou"}
# In a conversation it answers as soon as you have finished: when it reads like a whole sentence and
# Smart Turn thinks that it sounds like one. When it ends on a word like "to", it waits longer.
JUDGE, SOON, LATER = .5, .7, 2.5           # seconds of quiet: when it thinks about that, and when your turn ends
SOUNDS_DONE = .5
DANGLING = re.compile(r"\b(?:and|or|but|so|then|because|if|when|while|that|which|who|to|the|an?|my|your|his|her|their|our|its|of|for|with|at|in|on|by"
                      r"|from|into|about|as|than|is|are|was|were|will|would|can|could|should|i|we|they|he|she|it's|i'm|um|uh|er|erm|like|also|remind me(?: too)?)\W*$", re.I)
# Its name, as it gets written down, at the start of what you say.
NAME = re.compile(r"\W*(?:(?:hey|hi|hello|ok|okay|oi|yo|um|uh|so|right|morning|good morning|good evening)\W+)*(?:juno|juna|juneau|junot|juno's)\b\W*", re.I)
# What its name can turn into. Only counts right after it was heard as its name.
LIKE_NAME = re.compile(r"\W*(?:(?:hey|hi|hello|ok|okay|oi|yo)\W+)*(?:j[uoea]\w{1,6}|gino|geno|genoa|june?o?\w{0,3})\b\W*", re.I)
# "Juno, stop" said quickly runs into one word, or into others. Only when that is all you said, and only while it has a task.
BLURRED = re.compile(r"\W*(?:(?:hey|ok|okay|oi|no)\W+)*(?:juno'?(?:s|st|sto|stop\w*|bs?|be|ps?|pe)"
                     r"|(?:juno|juna|juneau|junot|gino|(?:do )?you know|do (?:no|know))\W+(?:stop\w*|style|stuff|stock|step|stub))\W*", re.I)
# Its name in the middle of other talk, such as a video that plays. Not when somebody only speaks about Juno.
_MENTION = r"(?!'s| (?:is|was|has|had|and|mission|probe|spacecraft|orbit\w*|reach\w*|arriv\w*|launch\w*)\b)"
AMID = re.compile(rf"(?:(?P<before>[\w']+[.,!?]*)\W+|^\W*)(?:juno|juna|juneau|junot)\b{_MENTION}\W*", re.I)
ABOUT_IT = re.compile(r"\bjun(?:o|a|eau|ot)\b", re.I)
_ABOUT = {"the", "a", "an", "of", "to", "with", "for", "about", "from", "by", "at", "in", "on", "and", "or", "is", "was", "called", "named", "told", "tell", "asked",
          "ask", "goddess", "probe", "spacecraft", "mission", "craft", "film", "movie", "nasa's", "this", "that", "my", "your", "his", "her", "their", "our", "like"}
# What makes it quiet while it talks. Always with its name, so that other talk in the room doesn't.
_NAMED, _QUIET = r"(?:juno|juna|juneau|junot|juno's|you know)", r"(?:stop\w*|quiet|be quiet|shut up|shush|enough|that's enough|pause)"
STOP = re.compile(rf"\b{_NAMED}\W+(?:(?:please|ok|okay|just|can you)\W+)*{_QUIET}\b|\b{_QUIET}\W+(?:(?:it|talking|now|please)\W+)*{_NAMED}\b", re.I)
# Over its own voice a short "stop" gets blurred: "Junos", "Juno stuff". Its name and next to nothing else will do.
CALLED = re.compile(r"\W*(?:(?:hey|ok|okay|oi|stop|no)\W+)*jun(?:o|e|a|y)?\w{0,4}(?:\W+\w+)?\W*", re.I)
SOUNDS = r"<(?:laugh|sigh|breath)>"
# Asked for a laugh within a sentence, Supertonic mostly gives a hiss or nothing, and each try is different.
# These were picked by ear: the voice, and the start and speed that give a real one. Other voices don't laugh.
LAUGHS = {"F4": (12, .72)}
LOOK = 1.7             # seconds it goes over at a time, to find its name amid other talk
LOOK_EVERY = .5
AFTER_NAME = 12.0      # seconds you have to say something after its name
FIRST_LOOKS = (.4, .65, .9, 1.4)   # seconds into what is said. Early, because it should react at once
CUDA_FILES = [Path.home() / ".unsloth/studio/unsloth_studio/Lib/site-packages/torch/lib"]


def _amid(text: str) -> re.Match | None:
    """Its name amid other talk, when it seems to be called."""
    return next((m for m in AMID.finditer(text) if (m["before"] or "").lower() not in _ABOUT), None)


def _without_code(tokens: Iterable[str]) -> Iterable[str]:
    """Leave out ``` blocks, including when the marks arrive split over pieces."""
    held, inside = "", False
    for token in tokens:
        held += token
        while (at := held.find("```")) >= 0:
            if not inside and held[:at]:
                yield held[:at] + "\n"
            held, inside = held[at + 3:], not inside
        ticks = len(held) - len(held.rstrip("`"))        # maybe the start of a mark
        whole = held[:len(held) - ticks]
        if whole and not inside:
            yield whole
        held = held[len(whole):]
    if held and not inside:
        yield held


def _sentences(tokens: Iterable[str]) -> Iterable[str]:
    """Group streamed text into sentences, so speech starts before the reply ends."""
    held = ""
    for token in _without_code(tokens):
        held += token
        while True:
            cut = next((m.end() for m in re.finditer(r"[.!?][\"')\]]*\s+|\n+", held)
                        if len(held[:m.end()].strip()) >= 12), None)
            if cut is None:
                break
            yield held[:cut]
            held = held[cut:]
    if held.strip():
        yield held


def speakable(text: str) -> str:
    """Drop what makes no sense out loud: code, links, Markdown marks, emoji."""
    text = re.sub(r"```.*?(```|$)", " ", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"^[\s|:\-]+$", "", text, flags=re.M)      # table rules
    text = re.sub(r"^\s*(#+|[-*+>]|\d+[.)])\s+", "", text, flags=re.M)
    text = re.sub(r"</?(?!(?:laugh|sigh|breath)>)[a-zA-Z][^<>\n]{0,80}>", " ", text)
    text = re.sub(r"[*_`#|~]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text if re.search(r"\w", text) else ""


def _short(sentence: str) -> Iterable[str]:
    """Cut an endless sentence at a comma or a space."""
    while len(sentence) > LONGEST_PIECE:
        part = sentence[:LONGEST_PIECE]
        cut = max(part.rfind(m) for m in (", ", "; ", ": "))
        cut = cut + 1 if cut > 60 else part.rfind(" ") if " " in part else LONGEST_PIECE
        yield sentence[:cut]
        sentence = sentence[cut:].strip()
    yield sentence


def _trim(audio: np.ndarray, rate: int) -> np.ndarray:
    """Drop most of the silence around a sentence, so the next one follows naturally."""
    heard = np.flatnonzero(np.abs(audio) > .004)
    if not len(heard):
        return audio[:0]
    return audio[max(0, heard[0] - int(QUIET_BEFORE * rate)):heard[-1] + int(QUIET_AFTER * rate)]


def _for_ears(audio: np.ndarray, rate: int) -> np.ndarray:
    """The same sound at the rate the mic uses, without what that can't hold."""
    n = np.arange(-40, 41)
    smooth = np.sinc(n * 2 * 7400 / rate) * np.hanning(83)[1:-1]
    audio = np.convolve(audio, smooth / smooth.sum(), "same")
    at = np.arange(0, len(audio), rate / RATE)
    return np.interp(at, np.arange(len(audio)), audio).astype(np.float32)


def _cuda_folder() -> Path | None:
    """Where NVIDIA's files are, if the graphics card can be used."""
    import onnxruntime as ort
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        return None
    return next((f for f in CUDA_FILES if (f / "cudnn64_9.dll").is_file() and (f / "cublasLt64_13.dll").is_file()), None)


def _mood(words: str) -> str:
    if found := re.search(r"<(laugh|sigh)>", words):
        return found[1]
    return "bright" if "!" in words else "curious" if "?" in words else "calm"


# How each kind of sentence is said: how much more the voice rises and falls, how many
# semitones higher it is, and how fast. By itself Supertonic says everything much the same way.
DELIVERY = {"calm": (1.6, 0, 1), "bright": (1.9, 1.2, 1.05), "curious": (1.7, .6, 1), "sigh": (1.5, -1, .92), "laugh": (1.9, 1, 1.03)}


def _pitch(audio, rate):
    """Pitch in Hz every 5 ms, 0 where there is none (s, f, pauses)."""
    down = max(1, rate // 11000)
    low = np.convolve(audio, np.ones(down) / down, "same")[::down]
    r = rate / down
    size, hop = int(.04 * r), .005 * r
    at = (np.arange(int(len(low) / hop) + 1) * hop).astype(int)
    padded = np.pad(low, (size // 2, size))
    frames = padded[at[:, None] + np.arange(size)]
    loud = np.sqrt((frames ** 2).mean(1))
    window = np.hanning(size)
    n = 2 ** int(np.ceil(np.log2(2 * size)))
    alike = np.fft.irfft(np.abs(np.fft.rfft(frames * window, n)) ** 2)[:, :size]
    shape = np.fft.irfft(np.abs(np.fft.rfft(window, n)) ** 2)[:size]
    alike = alike / (alike[:, :1] + 1e-9) / (shape / shape[0] + 1e-3)
    first, last = int(r / 420), int(r / 75)
    part = alike[:, first:last]
    # The shortest period that fits nearly as well as the best one: not an octave too low.
    best = np.argmax(part >= part.max(1, keepdims=True) * .9, 1)
    for i in range(len(best)):
        while best[i] + 1 < part.shape[1] and part[i, best[i] + 1] > part[i, best[i]]:
            best[i] += 1
    k = np.clip(best + first, 1, size - 2)
    i = np.arange(len(k))
    a, b, c = alike[i, k - 1], alike[i, k], alike[i, k + 1]
    k = k + np.clip((a - c) / (2 * (a - 2 * b + c) - 1e-9), -.5, .5)
    voiced = (part.max(1) > .55) & (loud > .06 * loud.max())
    hz = np.where(voiced, r / k, 0)
    out = hz.copy()                        # drop lone jumps
    for i in range(len(hz)):
        near = hz[max(0, i - 3):i + 4]
        near = near[near > 0]
        out[i] = np.median(near) if hz[i] and len(near) >= 4 else 0
    return out


def _lively(audio, rate, much=1.4, lift=0.0):
    """Makes the voice rise and fall more (much times as far, lift semitones higher), without
    changing its length or its sound. Pitch-synchronous overlap-add."""
    hz = _pitch(audio, rate)
    if (hz > 0).sum() < 20:
        return audio
    middle = np.exp(np.median(np.log(hz[hz > 0])))
    step = .005 * rate
    semis, on = np.zeros(len(hz)), hz > 0
    semis[on] = np.clip(12 * np.log2(hz[on] / middle), -9, 9) * (much - 1) + lift
    semis = np.clip(semis, -5, 6)
    # A smooth change, without steps where the voice starts and stops.
    w = np.hanning(9)
    semis = np.convolve(np.pad(semis, 4, "edge"), w / w.sum(), "valid")
    marks, i, n = [], 0.0, len(audio)
    edge = rate // 10
    around = np.pad(audio, edge)
    while i < n:
        f = hz[min(len(hz) - 1, int(i / step))]
        if f:
            p = rate / f
            a, b = int(max(0, i - .2 * p)), int(min(n, i + .2 * p + 1))
            if marks and marks[-1][1] and b - a > 4:
                q, h = marks[-1][0], int(p * .6)
                ref = around[q + edge - h:q + edge + h]
                seg = around[a + edge - h:b + edge + h]
                i = a + int(np.argmax(np.correlate(seg, ref, "valid")))
            else:
                b = int(min(n, i + p))
                i = i + int(np.argmax(audio[int(i):b])) if b > int(i) else i
            marks.append((int(i), p))
            i += p
        else:
            marks.append((int(i), 0))
            i += step
    at = np.array([m[0] for m in marks])
    out, total = np.zeros(n + rate), np.full(n + rate, 1e-6)
    t = float(at[0])
    while t < n:
        j = int(np.argmin(np.abs(at - t)))
        m, p = marks[j]
        half = int(p or step)
        win = np.hanning(2 * half + 1)
        s = int(t) if p else m
        if s >= n:
            break
        piece = around[m + edge - half:m + edge + half + 1] * win
        a = max(0, s - half)
        cut = a - (s - half)
        out[a:a + len(piece) - cut] += piece[cut:]
        total[a:a + len(piece) - cut] += win[cut:]
        if p:
            t += p / 2 ** (semis[min(len(semis) - 1, int(t / step))] / 12)
        else:
            t = max(t + 1, at[j + 1] if j + 1 < len(at) else n)
    return (out[:n] / np.maximum(total[:n], .3)).astype(np.float32)


def _softer(audio, rate):
    """Less edge around 3-6 kHz, a little more warmth below 250 Hz."""
    f = np.fft.rfftfreq(len(audio), 1 / rate) + 1
    db = -4 * np.exp(-(np.log2(f / 4200) / .8) ** 2) + 2 / (1 + (f / 260) ** 4)
    return np.fft.irfft(np.fft.rfft(audio) * 10 ** (db / 20), len(audio)).astype(np.float32)


def _loudness(audio: np.ndarray, floor: float, span: float) -> float:
    """0 to 1, in the way ears hear it."""
    loud = float(np.sqrt((audio ** 2).mean())) if len(audio) else 0.0
    return round(min(1.0, max(0.0, (20 * math.log10(loud + 1e-6) + floor) / span)), 2)


def _own_words(heard: str, said: str) -> bool:
    """Whether the mic only caught what Juno itself was saying, perhaps written a bit wrong."""
    bare = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())
    got, own = bare(heard), bare(said)
    same = SequenceMatcher(None, own, got, autojunk=False).get_matching_blocks()
    return sum(b.size for b in same if b.size >= 3) >= .6 * len(got)


class _Echo:
    """Takes Juno's own voice out of what the mic hears, so only yours is left.

    It knows exactly what is being played and learns how that sounds at the mic (a
    frequency-domain Kalman filter, half a second long). It also knows how unsure it
    still is, and mutes what could be left over. The delay from speakers to mic changes
    a little each time they start, so each time it first looks where its voice is."""
    HOP, PARTS = 256, 32
    AGAIN = 4                              # times it goes over the first seconds
    LINE_UP = .4                           # seconds of its voice needed for that
    SHIFT = int(.09 * RATE)                # the most the delay can change

    def __init__(self):
        self._lock = threading.Lock()
        size = (self.PARTS, self.HOP + 1)
        self._room, self._unsure = np.zeros(size, complex), np.exp(-np.arange(self.PARTS) / 12)[:, None] * np.ones(size)
        self._noise = np.full(self.HOP + 1, 1e-2)
        self._known: list = []             # what it had learned 0.5 to 1 seconds ago
        self._hops = 0
        self.heard = 0.0                   # seconds it has learned from
        self._lesson: list | None = []     # the first of them, to go over again
        self._window = np.sqrt(np.hanning(2 * self.HOP + 1)[:-1])
        self._past = self.HOP * (self.PARTS + 1) + self.SHIFT
        self.forget()

    def played(self, audio: np.ndarray) -> None:
        with self._lock:
            self._track = np.concatenate([self._track, audio])

    def forget(self) -> None:
        """Forgets the sound, not the room."""
        with self._lock:
            self._track = np.zeros(self._past, np.float32)    # what was played, then what comes next
        self._sent = np.zeros_like(self._room)
        self._before, self._tail = np.zeros((2, self.HOP))
        self._quiet, self._dry, self._lining_up, self._compare = 1.0, 1, False, []

    def undo(self) -> None:
        """Goes back to what it knew before you began to talk, which isn't part of the room."""
        if self._known:
            self._room, self._unsure = (x.copy() for x in self._known[0])

    @property
    def ready(self) -> bool:
        """Whether it can tell its own voice from yours now."""
        return self.heard >= LEARN and not self._lining_up

    def clean(self, mic: np.ndarray) -> np.ndarray:
        """The mic without Juno."""
        self.loud = 0.0                    # how loud Juno was in it
        self.rest: list = []               # the same with traces of Juno left, but nothing of you missing
        return np.concatenate([self._hop(mic[at:at + self.HOP]) for at in range(0, len(mic), self.HOP)]).astype(np.float32)

    def _next(self) -> np.ndarray:
        """What was played with this piece of the mic."""
        hop = self.HOP
        with self._lock:
            ahead = len(self._track) - self._past
            self._dry = self._dry + 1 if ahead < hop or (self._dry and ahead < (.1 + EARLY) * RATE and self._dry < 8) else 0
            if self._dry:                  # nothing is being played, or it only just began
                if ahead < hop:
                    self._dry = 1
                self._track = np.concatenate([self._track[:self._past], np.zeros(hop, np.float32), self._track[self._past:]])
            self._track = self._track[hop:]
            now = self._track[self._past - hop:self._past]
        if np.abs(now).max() > .01:
            if self._quiet >= .3 and self.heard >= LEARN:
                self._lining_up, self._compare = True, []
            self._quiet = 0.0
            self.heard += hop / RATE
        else:
            self._quiet += hop / RATE
        return now

    def _line_up(self, mic, guess) -> None:
        self._compare.append((mic, guess))
        if len(self._compare) * self.HOP < self.LINE_UP * RATE:
            return
        heard, own = (np.concatenate([c[i] for c in self._compare]) for i in (0, 1))
        size = 2 * len(heard)
        match = np.fft.irfft(np.fft.rfft(heard, size) * np.conj(np.fft.rfft(own, size)))
        match = np.concatenate([match[-self.SHIFT:], match[:self.SHIFT]]) / (math.sqrt(float(heard @ heard) * float(own @ own)) + 1e-9)
        best = int(match.argmax())
        if match[best] < .4 and len(self._compare) * self.HOP < 1.2 * RATE:
            return                         # you may be talking too: listen a bit longer
        self._lining_up = False
        if match[best] >= .4 and (late := best - self.SHIFT):
            with self._lock:               # move the track, and work out again what was sent
                if late > 0:
                    self._track = np.concatenate([np.zeros(late, np.float32), self._track])
                else:
                    self._track = np.concatenate([self._track[-late:], np.zeros(max(0, self._past + late - len(self._track) - late), np.float32)])
                if len(self._track) < self._past:
                    self._track = np.pad(self._track, (0, self._past - len(self._track)))
                past = self._track[:self._past]
            for k in range(self.PARTS):
                end = self._past - k * self.HOP
                self._sent[k] = np.fft.rfft(past[end - 2 * self.HOP:end])

    def _learn(self, mic, miss, sent, power) -> None:
        hop = self.HOP
        for first in (True, False):        # twice from each piece
            error = np.fft.rfft(np.concatenate([np.zeros(hop), miss]))
            left = (self._unsure * power).sum(axis=0) * .5
            if first:
                self._noise = .8 * self._noise + .2 * np.maximum(np.abs(error) ** 2 - left, 0) + 1e-6
            gain = self._unsure / (left + self._noise + 1e-6)
            step = np.fft.irfft(gain * np.conj(sent) * error, axis=1)
            step[:, hop:] = 0
            self._room += np.fft.rfft(step, axis=1)
            self._unsure = np.maximum(1 - .5 * gain * power, 0) * self._unsure
            if first:
                miss = mic - np.fft.irfft((self._room * sent).sum(axis=0))[hop:]
        self._unsure = .998 * self._unsure + 1e-4 * np.abs(self._room) ** 2 + 1e-8

    def _hop(self, mic):
        hop = self.HOP
        self._next()
        self._sent = np.roll(self._sent, 1, axis=0)
        self._sent[0] = np.fft.rfft(self._track[self._past - 2 * hop:self._past])
        guess = np.fft.irfft((self._room * self._sent).sum(axis=0))[hop:]
        if self._lining_up:
            self._line_up(mic, guess)
            guess = np.fft.irfft((self._room * self._sent).sum(axis=0))[hop:]
        power = np.abs(self._sent) ** 2
        left = (self._unsure * power).sum(axis=0)          # how much echo it may miss
        rest = mic - guess
        self.loud = max(self.loud, math.sqrt(float(guess @ guess) / hop))
        if left.max() > 1e-6 and not self._lining_up:
            self._hops += 1
            if self._hops % 32 == 0 and self.ready:
                self._known = [*self._known, (self._room.copy(), self._unsure.copy())][-2:]
            self._learn(mic, rest, self._sent, power)
            if self._lesson is not None and self.heard > 0:
                self._lesson.append((mic, self._sent.copy()))
                if self.heard >= LEARN:
                    lesson, self._lesson = self._lesson, None
                    for _ in range(self.AGAIN):
                        for was, sent in lesson:
                            self._learn(was, was - np.fft.irfft((self._room * sent).sum(axis=0))[hop:], sent, np.abs(sent) ** 2)
        self.rest.append(rest)
        sound = np.fft.rfft(np.concatenate([self._before, rest]) * self._window)
        self._before = rest
        echo = np.abs((self._room * self._sent).sum(axis=0)) ** 2
        sound *= np.sqrt(np.clip(1 - 4 * (.5 * left + .02 * echo) / (np.abs(sound) ** 2 + 1e-9), 0, 1))
        sound = np.fft.irfft(sound) * self._window
        done, self._tail = sound[:hop] + self._tail, sound[hop:]
        return done


class _Kokoro:
    def __init__(self, folder: Path, session):
        from kokoro_onnx import Kokoro
        self._model = Kokoro.from_session(session(folder / "kokoro-v1.0.onnx"), str(folder / "voices-v1.0.bin"))

    def create(self, words, voice, speed, fast):
        words = re.sub(SOUNDS, " ", words)
        if not re.search(r"\w", words):
            return np.zeros(0, np.float32), RATE
        return self._model.create(words, voice=voice, speed=speed, lang="en-gb" if voice.startswith("b") else "en-us")


class _Supertonic:
    """Supertonic 3. After the sample code of https://github.com/supertone-inc/supertonic
    (MIT License, Copyright (c) 2025 Supertone Inc.)."""
    _SAME = {"\u2013": "-", "\u2011": "-", "\u2014": "-", "\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'",
             "\u00b4": "'", "[": " ", "]": " ", "/": " ", "\\": " ", "\u2192": " ", "\u2190": " ", "@": " at ",
             "e.g.,": "for example, ", "i.e.,": "that is, "}

    def __init__(self, folder: Path, session):
        self._folder, self._styles, self._laughs = folder, {}, {}
        sizes = json.loads((folder / "onnx" / "tts.json").read_text("utf-8"))
        self._letters = json.loads((folder / "onnx" / "unicode_indexer.json").read_text("utf-8"))
        self.rate = sizes["ae"]["sample_rate"]
        self._step = sizes["ae"]["base_chunk_size"] * sizes["ttl"]["chunk_compress_factor"]
        self._depth = sizes["ttl"]["latent_dim"] * sizes["ttl"]["chunk_compress_factor"]
        self._length, self._text, self._sound, self._wave = (
            session(folder / "onnx" / f"{n}.onnx") for n in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder"))

    def _style(self, voice):
        if voice not in self._styles:
            data = json.loads((self._folder / "voice_styles" / f"{voice}.json").read_text("utf-8"))
            self._styles[voice] = [np.array(data[k]["data"], np.float32).reshape(data[k]["dims"]) for k in ("style_ttl", "style_dp")]
        return self._styles[voice]

    def _ids(self, words):
        words = unicodedata.normalize("NFKD", words)
        for a, b in self._SAME.items():
            words = words.replace(a, b)
        words = re.sub(r"\s+([,.!?;:'])", r"\1", re.sub(r"\s+", " ", words)).strip()
        if not re.search(r"[.!?;:,'\")}\u2026>]$", words):
            words += "."
        known = [self._letters[ord(c)] for c in f"<en>{words}</en>" if ord(c) < len(self._letters)]
        return np.array([[i for i in known if i >= 0]], np.int64)

    def create(self, words, voice, speed, fast):
        if "<laugh>" not in words:
            return self._speak(words, voice, speed, fast), self.rate
        first = words.index("<laugh>") <= len(words) / 2       # at the end of the sentence that it is nearest to
        words = " ".join(words.replace("<laugh>", " ").split())
        laugh = self._laugh(voice)
        if not re.search(r"\w", re.sub(SOUNDS, "", words)):
            return laugh, self.rate
        said = _trim(self._speak(words, voice, speed, fast), self.rate)
        if not len(laugh) or not len(said):
            return said, self.rate
        level = lambda a: float(np.sqrt((a[np.abs(a) > .01] ** 2).mean())) if (np.abs(a) > .01).any() else 1.0  # noqa: E731
        laugh = laugh * (.8 * level(said) / level(laugh))
        gap = np.zeros(int(.14 * self.rate), np.float32)
        return np.concatenate([laugh, gap, said] if first else [said, gap, laugh]).astype(np.float32), self.rate

    def _laugh(self, voice):
        """The same laugh each time, just as the voice makes it: changing its pitch would spoil it."""
        if voice not in LAUGHS:
            return np.zeros(0, np.float32)
        if voice not in self._laughs:
            start, speed = LAUGHS[voice]
            laugh = _trim(self._make("<laugh>", voice, speed, 8, np.random.default_rng(start)), self.rate).copy()
            fade = min(len(laugh), int(.02 * self.rate))
            laugh[len(laugh) - fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
            self._laughs[voice] = laugh
        return self._laughs[voice]

    def _speak(self, words, voice, speed, fast):
        much, lift, pace = DELIVERY[_mood(words)]
        # Its own sigh often comes out as a stray word ("So fine"), so a sigh is only heard in how the words are said.
        words = " ".join(words.replace("<sigh>", " ").split())
        if not re.search(r"\w", re.sub(SOUNDS, "", words)):
            return np.zeros(0, np.float32)
        audio = self._make(words, voice, speed * pace, 8 if fast else 5)   # more steps sound better; the processor has time for 5
        said = _softer(_lively(audio, self.rate, much, lift), self.rate)
        # Just as loud as before: louder would make it harder to talk over.
        return said * float(np.sqrt((audio ** 2).mean() / ((said ** 2).mean() + 1e-9)))

    def _make(self, words, voice, speed, steps, dice=None):
        """The voice's own sound."""
        style, rhythm = self._style(voice)
        ids = self._ids(words)
        mask = np.ones((1, 1, ids.shape[1]), np.float32)
        seconds = self._length.run(None, {"text_ids": ids, "style_dp": rhythm, "text_mask": mask})[0] / speed
        text = self._text.run(None, {"text_ids": ids, "style_ttl": style, "text_mask": mask})[0]
        samples = int(seconds[0] * self.rate)
        size = max(1, -(-samples // self._step))
        sound = (1.15 * (dice or np.random.default_rng()).standard_normal((1, self._depth, size))).astype(np.float32)
        for i in range(steps):
            sound = self._sound.run(None, {
                "noisy_latent": sound, "text_emb": text, "style_ttl": style, "text_mask": mask,
                "latent_mask": np.ones((1, 1, size), np.float32),
                "current_step": np.array([i], np.float32), "total_step": np.array([steps], np.float32)})[0]
        return self._wave.run(None, {"latent": sound})[0][0][:samples]


class _Silence:
    """Stands in for the speakers in tests: same timing, no sound."""
    def __init__(self, rate): self.rate = rate
    def start(self): pass
    def write(self, audio): time.sleep(len(audio) / self.rate)
    def stop(self): pass
    def abort(self): pass


class _Far:
    """The speaker of another device. It gets the sound a moment early, so that a slow line doesn't stutter."""
    LEAD = .5
    def __init__(self, rate, send): self.rate, self.send, self.sent = rate, send, 0.0
    def start(self): self.began = time.monotonic()
    def write(self, audio):
        pcm = (np.clip(audio.ravel(), -1, 1) * 32767).astype("<i2").tobytes()
        self.send("sound", {"rate": self.rate, "pcm": base64.b64encode(pcm).decode()})
        self.sent += len(audio) / self.rate
        self.began = max(self.began, time.monotonic() - self.sent)    # after a gap in what there was to say
        time.sleep(max(0, self.sent - self.LEAD - (time.monotonic() - self.began)))
    def stop(self): time.sleep(max(0, self.sent - (time.monotonic() - self.began)))
    def abort(self): self.send("sound", {"rate": 0, "pcm": ""})      # quiet at once


def _quick_start(sentences: Iterable[str]) -> Iterable[str]:
    """Split the first sentence at its commas. A whole sentence takes seconds to prepare,
    and a few words are ready much sooner; the rest is prepared while they play."""
    sentences = iter(sentences)
    piece = ""
    for part in re.split(r"(?<=[,;:])\s+|\s+(?=[\u2014\u2013]\s)", next(sentences, "")):
        piece = f"{piece} {part}" if piece else part
        if len(piece) >= 12:
            yield piece
            piece = ""
    if piece:
        yield piece
    yield from sentences


class _Take:
    """One recording, from start to its "idle"."""
    def __init__(self):
        self.end = threading.Event()       # finish recording
        self.drop = False                  # ...and throw it away
        self.patience = GIVE_UP            # seconds to wait for the first word
        self.pause = PAUSE                 # seconds of quiet that end it
        self.talk = False                  # words for Juno: it judges whether you have finished
        self.writing = False               # the mic is closed, the words are being written down
        self.over = False                  # "idle" has been sent; say nothing more
        self.thread: threading.Thread | None = None


class _Guard:
    """The mic while Juno works or talks, so you can talk over it."""
    def __init__(self, stop_only: bool = False):
        self.stop_only = stop_only         # only "Juno, stop" counts
        self.end = threading.Event()
        self.open = threading.Event()      # the mic has begun
        self.hearing = False               # you are talking, or it seems so
        self.thread: threading.Thread | None = None


class Voice:
    def __init__(self, on_event: Callable[[str, object], None], *,
                 models: str | Path | None = None, voice: str = "F4", speed: float = SPEED, card: bool = True,
                 language: str = "en", threads: int = 4, silent: bool = False,
                 mic: int | str | None = None, speaker: int | str | None = None):
        self._emit_to = on_event
        self._models = Path(models or Path(__file__).resolve().parent / "models")
        self._threads, self._language, self._silent = threads, language, silent
        self.voice, self.speed, self.mic, self.speaker = voice, speed, mic, speaker
        self.guard_pause = PAUSE
        self._card = card                  # try the graphics card
        self._lock = threading.RLock()
        self._model_lock = threading.Lock()
        self._write_down = self._mouth = self._vad = None
        self._take: _Take | None = None    # the current recording
        self._talk = 0                     # goes up whenever reading should change or stop
        self._last_say = 0
        self._audio_lock = threading.Lock()
        self._streams = 0
        self._closed = False
        self._guard: _Guard | None = None
        self._held = False                 # reading waits, because you may be talking
        self._saying = ""                  # the sentence being read
        self._said = ""                    # the last few
        self._second = None                # for short words it isn't sure of
        self.far, self._fed = False, None   # a conversation on another device, and what its mic sends
        self._turn = None                  # Smart Turn, once it is needed
        self._certain = 0.0                # how sure it was of the last words: 0 is completely
        self._echo = _Echo()
        self._reading = 0                  # answers being read, or about to be
        self._waker: threading.Event | None = None     # set to end the wait for its name
        self._woken_drop = threading.Event()
        self._rest_until = 0.0             # the conversation gets this long to begin

    # ---- models ----
    def warm(self) -> None:
        """Load everything ahead of time; otherwise it loads on first use."""
        self._load_ears()
        self._load_mouth()

    def _load_ears(self):
        with self._model_lock:
            if self._write_down is None:
                from faster_whisper.vad import get_vad_model
                self._vad = get_vad_model()
                folder = self._models / "parakeet"
                self._write_down = self._parakeet(folder) if folder.is_dir() else self._whisper()
                if not folder.is_dir():
                    self._second = "not needed"

    def _parakeet(self, folder):
        """NVIDIA Parakeet. On British speakers it gets half as many words wrong as Whisper base."""
        import onnx_asr
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        options = ort.SessionOptions()
        options.intra_op_num_threads = self._threads
        options.enable_cpu_mem_arena = False
        model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v2", str(folder), quantization="int8",
                                    providers=["CPUExecutionProvider"], sess_options=options).with_timestamps()

        def write_down(audio):
            heard = model.recognize(audio, sample_rate=RATE)
            self._certain = float(np.mean(heard.logprobs)) if heard.logprobs else 0.0
            return heard.text.strip()
        return write_down

    def _whisper(self):
        from faster_whisper import WhisperModel
        model = WhisperModel(str(self._models / "whisper"), device="cpu", compute_type="int8",
                             cpu_threads=self._threads, local_files_only=True)

        def write_down(audio):
            segments, _ = model.transcribe(
                audio, language=self._language, beam_size=1, condition_on_previous_text=False,
                # From noise it can otherwise write on and on, and then start over up to five times.
                temperature=(0, .4), max_new_tokens=min(220, 24 + 10 * len(audio) // RATE))
            return " ".join(s.text.strip() for s in segments
                            if not (s.no_speech_prob > .6 and s.avg_logprob < -.7)).strip()
        return write_down

    def _sounds_done(self, audio) -> float:
        """How sure Smart Turn is that you have finished, from 0 to 1. Below 0 without it."""
        if self._turn is None:
            path = self._models / "turn" / "smart-turn-v3.2-cpu.onnx"
            if not path.is_file():
                self._turn = "missing"
                return -1
            import onnxruntime as ort
            from faster_whisper.feature_extractor import FeatureExtractor
            options = ort.SessionOptions()
            options.intra_op_num_threads, options.inter_op_num_threads = min(4, self._threads), 1
            options.enable_cpu_mem_arena = False
            self._turn = (ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"]), FeatureExtractor(chunk_length=8))
        if self._turn == "missing":
            return -1
        model, features = self._turn
        audio = audio[-8 * RATE:]          # it wants the last 8 seconds, with silence in front
        audio = np.pad(audio, (8 * RATE - len(audio), 0))
        audio = (audio - audio.mean()) / math.sqrt(float(audio.var()) + 1e-7)
        return float(model.run(None, {"input_features": features(audio, padding=0)[None, :, :800].astype(np.float32)})[0][0][0])

    def _wait_after(self, text: str, audio, usual: float) -> float:
        """How much quiet ends your turn, now that this has been said."""
        if not text:
            return usual
        if DANGLING.search(text):
            return max(usual, LATER)
        if re.sub(r"[^a-z]", "", text.lower()) in SHORT_WORDS:     # too short to have a melody
            return SOON
        return SOON if re.search(r"[.?!]$", text) and self._sounds_done(audio) > SOUNDS_DONE else usual

    def _load_mouth(self, voice: str = ""):
        """The voice that is chosen now, loaded and warm."""
        kind = _Supertonic if re.fullmatch(r"[FM]\d", voice or self.voice) else _Kokoro
        with self._model_lock:
            if not isinstance(self._mouth, kind):
                self._mouth = None         # one voice model at a time
                self._mouth = self._new_mouth(kind, voice or self.voice)
            return self._mouth

    def _new_mouth(self, kind, voice):
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        folder = self._models / ("supertonic" if kind is _Supertonic else "kokoro")
        files = _cuda_folder() if self._card else None
        self._card = files is not None
        if files:
            os.add_dll_directory(str(files))
            ort.preload_dlls(directory=str(files))

        def session(path):
            options = ort.SessionOptions()
            options.log_severity_level = 3
            if self._card:                 # take only the memory it needs; the model has the rest
                chosen = [("CUDAExecutionProvider", {"arena_extend_strategy": "kSameAsRequested",
                                                     "cudnn_conv_algo_search": "HEURISTIC", "cudnn_conv_use_max_workspace": "0"}),
                          "CPUExecutionProvider"]
            else:
                chosen = ["CPUExecutionProvider"]
                options.intra_op_num_threads = self._threads
                options.enable_cpu_mem_arena = False      # far less memory, same speed
            made = ort.InferenceSession(str(path), options, providers=chosen)
            if self._card and made.get_providers()[0] != "CUDAExecutionProvider":
                raise RuntimeError("the graphics card can't be used")
            return made

        try:
            mouth = kind(folder, session)
            mouth.create("Hi there.", voice, SPEED, self._card)   # the first time is slow
            return mouth
        except Exception as e:
            if not self._card:
                raise
            print(f"voice: using the processor: {type(e).__name__}", file=sys.stderr)
            self._card = False
            return self._new_mouth(kind, voice)

    def _create(self, words):
        """Words to sound. If the graphics card is full, carry on with the processor."""
        voice = self.voice
        mouth = self._load_mouth(voice)
        try:
            audio, rate = mouth.create(words, voice, self.speed, self._card)
        except Exception as e:
            if not self._card:
                raise
            print(f"voice: going on with the processor: {type(e).__name__}", file=sys.stderr)
            with self._model_lock:
                self._card, self._mouth = False, None
            audio, rate = self._load_mouth(voice).create(words, voice, self.speed, False)
        return _trim(np.asarray(audio, dtype=np.float32), rate), rate

    def _emit(self, name, value=None):
        if not self._closed:
            try:
                self._emit_to(name, value)
            except Exception:              # a listener's fault must not stop the audio
                pass

    # ---- sound devices ----
    def _open(self, kind, **settings):
        """Open a stream on the device Windows uses right now. The sound library only
        looks for devices when it starts, so restart it if nothing is using it."""
        import sounddevice as sd
        with self._audio_lock:
            if self._streams == 0:
                sd._terminate()
                sd._initialize()
            stream = getattr(sd, kind)(**settings)
            self._streams += 1
        return stream

    def _shut(self, stream):
        with self._audio_lock:
            self._streams -= 1
            stream.close()

    # ---- listening ----
    @property
    def listening(self) -> bool:
        return self._take is not None

    def start(self, source: Iterable[np.ndarray] | None = None, patience: float = GIVE_UP,
              pause: float = PAUSE, talk: bool = False) -> bool:
        """Start listening. False if it already is. `source` replaces the mic in tests.
        talk: a conversation, so it ends your turn as soon as you seem to have finished."""
        with self._lock:
            if self._guard and self._guard.hearing:
                return False               # you are already talking to it
        self.unguard()
        self.hush()                        # or it would hear itself
        last = self._take
        if last and last.drop and last.thread is not threading.current_thread():
            last.thread.join(1)            # cancelled a moment ago: let the mic close
        with self._lock:
            if self._closed or self._take is not None:
                return False
            take = self._take = _Take()
            take.patience, take.pause, take.talk = patience, pause, talk
            take.thread = threading.Thread(target=self._listen, args=(take, source), daemon=True)
            take.thread.start()
            return True

    def stop(self) -> None:
        if take := self._take:
            take.end.set()

    def cancel(self) -> None:
        self._woken_drop.set()
        self.unguard()
        with self._lock:
            if take := self._take:
                take.drop = True
                take.end.set()
                if take.writing:           # that can't be interrupted, so leave it behind
                    self._finish(take)

    def _finish(self, take) -> None:
        """Send "idle" once, and make room for the next recording."""
        with self._lock:
            if not take.over:
                take.over = True
                if self._take is take:
                    self._take = None
                self._emit("idle")

    def _tell(self, take, name, value=None) -> bool:
        """Send an event unless this recording was cancelled. The lock keeps it from
        arriving after the "idle" that a cancel sends."""
        with self._lock:
            if take.over or take.drop:
                return False
            take.writing = name == "transcribing"
            self._emit(name, value)
            return True

    def _mic_blocks(self):
        """Mono 16 kHz blocks from the mic. Windows converts from the device's own rate."""
        if self.far:
            yield from self._far_blocks()
            return
        blocks: queue.Queue = queue.Queue()
        channels = 2
        settings = dict(device=self.mic, samplerate=RATE, dtype="float32", blocksize=WINDOW * 2,
                        callback=lambda d, *_: blocks.put(d.copy()))
        try:
            stream = self._open("InputStream", channels=channels, **settings)
        except Exception:                  # a mic with a single channel
            channels = 1
            stream = self._open("InputStream", channels=channels, **settings)
        try:
            stream.start()
            energy = np.zeros(channels)
            while True:
                try:
                    d = blocks.get(timeout=2)
                except queue.Empty:
                    raise RuntimeError("the microphone stopped sending sound") from None
                # An interface often has the mic on one input only; averaging in the
                # empty one would halve the volume, so follow the louder input.
                energy = energy * .9 + (d ** 2).mean(axis=0)
                yield d[:, int(energy.argmax())]
        finally:
            self._shut(stream)

    def _far_blocks(self):
        """The mic of another device, never the one of this PC."""
        self._fed = fed = queue.Queue(maxsize=400)
        held = np.zeros(0, np.float32)
        try:
            while self.far:
                try:
                    held = np.concatenate([held, fed.get(timeout=6)])
                except queue.Empty:
                    raise RuntimeError("the other device stopped sending sound") from None
                while len(held) >= WINDOW * 2:
                    yield held[:WINDOW * 2]
                    held = held[WINDOW * 2:]
        finally:
            if self._fed is fed:
                self._fed = None

    def feed(self, pcm: bytes) -> None:
        if fed := self._fed:
            try:
                fed.put_nowait(np.frombuffer(pcm, "<i2").astype(np.float32) / 32768)
            except queue.Full:
                pass

    def _listen(self, take, source):
        try:
            loader = threading.Thread(target=self._load_ears, daemon=True)
            loader.start()                 # record at once, even while models load
            audio, spoke_at, checked, total, shown = [], None, 0, 0, 0.0
            judged, text, pause = None, None, take.pause    # judged: the end of the words that `text` and `pause` are about
            blocks = iter(source if source is not None else self._mic_blocks())
            for block in blocks:
                if total == 0:
                    self._tell(take, "listening")
                audio.append(np.asarray(block, dtype=np.float32))
                total += len(block)
                if len(block) and time.monotonic() - shown >= LEVEL_EVERY:
                    shown = time.monotonic()
                    self._emit("level", _loudness(audio[-1], 60, 50))
                if take.end.is_set() or total > (LONGEST + take.patience) * RATE:
                    break
                if self._vad is None or total - checked < RATE // 4:
                    continue
                checked = total
                recent = np.concatenate(audio[-(3 * RATE // max(1, len(block)) + 1):])
                recent = recent[len(recent) % WINDOW:]
                hits = np.flatnonzero(self._vad(recent).ravel() >= SPEECH)
                if len(hits):
                    if spoke_at is None:
                        self._tell(take, "began")
                    spoke_at = total - (len(recent) - (int(hits[-1]) + 1) * WINDOW)
                if judged is not None and spoke_at - judged > .1 * RATE:     # you went on
                    judged, text, pause = None, None, take.pause
                if take.talk and judged is None and spoke_at is not None and total - spoke_at > JUDGE * RATE and self._write_down:
                    whole = np.concatenate(audio)
                    judged, text = spoke_at, self._transcribe(whole)
                    pause = self._wait_after(text, whole, take.pause)
                if spoke_at is not None and total - spoke_at > pause * RATE:
                    break
                if spoke_at is None and total > take.patience * RATE:
                    break
            if hasattr(blocks, "close"):
                blocks.close()             # let go of the mic before the slow part
            if not audio or not self._tell(take, "transcribing"):
                return
            loader.join()
            if text is None or take.end.is_set():
                text = self._transcribe(np.concatenate(audio))
            self._tell(take, "text" if text else "nothing_heard", text or None)
        except Exception as e:             # shown in the app, never a crash
            print(f"voice: listening failed: {type(e).__name__}: {e}", file=sys.stderr)
            self._tell(take, "error", "Your device stopped sending sound. Try again." if self.far else "Juno couldn't use the microphone. Check that one is plugged in "
                                      "and that Windows lets desktop apps use it.")
        finally:
            self._finish(take)

    def _transcribe(self, audio, quick: bool = False) -> str:
        self._load_ears()
        padded = np.pad(audio, (0, -len(audio) % WINDOW))
        spoken = np.flatnonzero(self._vad(padded).ravel() >= SPEECH)
        if len(spoken) * WINDOW < LEAST_SPEECH * RATE:
            return ""
        margin = RATE // 3
        audio = audio[max(0, spoken[0] * WINDOW - margin):(spoken[-1] + 1) * WINDOW + margin]
        peak = float(np.abs(audio).max())
        if 0 < peak < .3:
            audio = audio * (.3 / peak)
        text = self._write_down(audio)
        # Parakeet turns a short "No." into "Yeah.", but it knows when it is unsure. Whisper
        # is slower and gets those right.
        if quick or len(text.split()) > 3 or (text and self._certain > UNSURE) or self._second == "not needed":
            return text
        if self._second is None:
            self._second = self._whisper() if (self._models / "whisper").is_dir() else "missing"
        if isinstance(self._second, str):  # better to ask again than to get it wrong
            return ""
        self._certain = 0.0
        return self._second(audio)

    # ---- its name ----
    def wake(self, on: bool, source: Iterable[np.ndarray] | None = None) -> None:
        """Listen for "Juno" whenever there is nothing else to do."""
        with self._lock:
            if on == bool(self._waker) or self._closed:
                return
            if on:
                self._waker = threading.Event()
                threading.Thread(target=self._wait_for_name, args=(self._waker, source), daemon=True).start()
            else:
                self._waker.set()
                self._waker = None

    def _free(self) -> bool:
        return not (self._take or self._guard or self._reading or self.far) and time.monotonic() >= self._rest_until

    def _wait_for_name(self, end, source) -> None:
        while not end.is_set():
            if not self._free():
                time.sleep(.1)
                continue
            blocks = None
            try:
                self._load_ears()
                blocks = iter(source) if source is not None else self._mic_blocks()
                self._hear_name(end, blocks)
            except Exception as e:         # no mic now, perhaps later
                print(f"voice: waiting for the name failed: {type(e).__name__}", file=sys.stderr)
                end.wait(10)
            finally:
                if hasattr(blocks, "close"):
                    blocks.close()
            if source is not None:
                return

    def _hear_name(self, end, blocks) -> None:
        """Writes down the first moment of what is said, and drops it unless it is the name. While
        the talk goes on, a video for example, it goes over the last moment again and again."""
        audio, total, checked = [], 0, 0
        began = looks = looked = 0         # when this talking began, how often it was written down, and when last
        spoke_at, about = 0, False         # about: the last look heard the name, but it wasn't called
        for block in blocks:
            if end.is_set() or not self._free():
                return
            block = np.asarray(block, dtype=np.float32)
            audio.append(block)
            total += len(block)
            if len(audio) * len(block) > (1.2 if not began else LOOK) * RATE:
                audio.pop(0)
            if total - checked < RATE // 8:
                continue
            checked = total
            recent = np.concatenate(audio[-(RATE // len(block)):])
            recent = recent[len(recent) % WINDOW:]
            if float(np.abs(recent[-RATE // 4:]).max()) < .002:       # silence: no need to look closer
                speech = np.zeros(1, bool)
            else:
                speech = self._vad(recent).ravel()[-10:] >= SPEECH
            if speech.sum() >= 3:
                spoke_at = total
                began = began or total
            quiet = total - spoke_at > .3 * RATE
            if not began or not (quiet or (total - began >= FIRST_LOOKS[looks] * RATE if looks < len(FIRST_LOOKS)
                                           else total - looked >= LOOK_EVERY * RATE)):
                continue
            looks, looked = looks + 1, total
            text = self._transcribe(np.concatenate(audio), quick=True)
            if looks <= len(FIRST_LOOKS) and (NAME.match(text) or BLURRED.fullmatch(text)) and not about:
                return self._called(end, blocks, audio, first=text)
            if _amid(text) and not about:
                return self._called(end, blocks, audio, amid=True, first=text)
            about = bool(ABOUT_IT.search(text)) # the same word is in the next look too
            if quiet:
                audio, began, looks = audio[-8:], 0, 0

    def _called(self, end, blocks, audio, amid: bool = False, first: str = "") -> None:
        """Its name was said: show and sound that at once, and write down what comes with it or after it.
        The mic stays open all the time, so no word gets lost. amid: something else was talking
        before, and may go on, so only what is about as loud as you counts. first: what was heard then."""
        self._woken_drop.clear()
        self._emit("waking")
        threading.Thread(target=self._chime, daemon=True).start()
        threading.Thread(target=self._warm_mouth, daemon=True).start()
        total = checked = spoke_at = 0
        shown, longer = 0.0, False         # longer: more than the name was said
        judged, pause = -1, PAUSE - .4
        alone = 0                          # when it was clear that only the name was said, so far
        loud = .5 * self._loudest(audio) if amid else 0.0
        text = None
        for block in blocks:
            if end.is_set() or not self._free() or self._woken_drop.is_set():
                break
            audio.append(np.asarray(block, dtype=np.float32))
            total += len(block)
            if time.monotonic() - shown >= LEVEL_EVERY:
                shown = time.monotonic()
                self._emit("level", _loudness(audio[-1], 60, 50))
            if total - checked < RATE // 8:
                continue
            checked = total
            recent = np.concatenate(audio[-(RATE // len(block)):])
            if ((self._vad(recent[len(recent) % WINDOW:]).ravel()[-6:] >= SPEECH).any()
                    and self._loudest(audio[-3:]) >= loud):
                spoke_at, longer = total, longer or bool(alone) or total > .8 * RATE
            if total - alone > (AFTER_NAME if amid or not longer else LONGEST) * RATE:
                break
            if longer and not amid and judged != spoke_at and total - spoke_at > JUDGE * RATE:
                judged, whole = spoke_at, np.concatenate(audio)
                pause = self._wait_after(self._transcribe(whole, quick=True), whole, PAUSE - .4)
            if total - spoke_at <= ((pause if judged == spoke_at else PAUSE - .4) if longer else .8) * RATE or (alone and not longer):
                continue
            text = self._after_name(audio, amid, alone, longer, total - spoke_at, first)
            if text is None or text:       # not its name after all, or something to do
                break
            # Only the name: go on listening, without what was heard so far.
            alone, longer, audio, text = total, False, audio[-(RATE // 4 // len(block)):], None
        if self._woken_drop.is_set():
            text = None
        elif text is None and longer and not end.is_set():     # it went on until the time was up
            text = self._after_name(audio, amid, alone, longer, total - spoke_at, first)
        self._rest_until = time.monotonic() + (3 if text else .3)
        self._emit("woken", {"called": bool(text), "text": (text or "")[:1].upper() + (text or "")[1:]})

    def _after_name(self, audio, amid, alone, longer, since, first) -> str | None:
        """What was said to it. Empty when that was only its name, None when it wasn't its name."""
        audio = np.concatenate(audio)
        if amid and since > RATE // 4:     # without what the others went on to say after you
            audio = audio[:len(audio) - (since - RATE // 4)]
        text = self._transcribe(audio, quick=not alone)
        if amid and not alone:             # others talk through it, so the first time may have been clearer
            before, now = _amid(first), NAME.match(text) or _amid(text)
            if before and (not now or len(first) - before.end() > len(text) - now.end()):
                text = first
        if not alone and (BLURRED.fullmatch(text) or BLURRED.fullmatch(first) and len(text.split()) <= 2):
            self._emit("blurred")          # stops the task, if there is one; otherwise it goes on as usual
        name = NAME.match(text) or (_amid(text) if amid else None)     # once more, now that all of it has been heard
        if not name and not alone:
            # It was its name the first time, and "Juno" can turn into "Journal" the second.
            name = LIKE_NAME.match(text)
            if not name and longer:
                return None
        rest = text[name.end():] if name else text if alone else ""
        return rest if re.search(r"\w", rest) and re.sub(r"\W", "", rest.lower()) not in NOT_WORDS else ""

    @staticmethod
    def _loudest(audio) -> float:
        """How loud the loudest moment is."""
        return max((float(np.sqrt((b ** 2).mean())) for b in audio), default=0.0)

    def _warm_mouth(self) -> None:
        try:
            self._load_mouth()
        except Exception as e:             # reported when there is something to read
            print(f"voice: loading failed: {type(e).__name__}", file=sys.stderr)

    def _chime(self) -> None:
        """Two soft notes: go on, I'm listening."""
        if self._silent:
            return
        rate = 24000
        t = np.arange(int(.11 * rate)) / rate
        fade = np.minimum(1, np.minimum(t, t[-1] - t) / .02)
        notes = np.concatenate([np.sin(2 * np.pi * f * t) * fade * .12 for f in (660, 880)] + [np.zeros(rate // 20)])
        try:
            out = self._open("OutputStream", device=self.speaker, channels=1, samplerate=rate, dtype="float32")
            try:
                out.start()
                out.write(notes.astype(np.float32).reshape(-1, 1))
                out.stop()
            finally:
                self._shut(out)
        except Exception as e:             # it listens all the same
            print(f"voice: no chime: {type(e).__name__}", file=sys.stderr)

    # ---- being talked over ----
    def guard(self, source: Iterable[np.ndarray] | None = None, stop_only: bool = False) -> None:
        """Keep an ear open while working or reading aloud, until you say something, or only for "Juno, stop"."""
        with self._lock:
            if self._closed or self._guard or self._take or self.far:
                return
            guard = self._guard = _Guard(stop_only)
            guard.thread = threading.Thread(target=self._watch, args=(guard, source), daemon=True)
            guard.thread.start()

    def _wait_for_mic(self) -> None:
        """Its voice must not start before the mic has: then it couldn't match the two."""
        guard, end = self._guard, time.monotonic() + 2
        while guard and guard is self._guard and not guard.open.is_set() and time.monotonic() < end:
            time.sleep(.01)

    def unguard(self) -> None:
        with self._lock:
            guard, self._guard, self._held = self._guard, None, False
        if guard:
            guard.end.set()
            if guard.thread is not threading.current_thread():
                guard.thread.join(1)       # let the mic close

    def _watch(self, guard, source):
        try:
            self._load_ears()
            self._echo.forget()
            blocks = self._mic_blocks() if source is None else iter(source)
            try:
                if guard.stop_only:
                    return self._hear_stop(guard, blocks)
                need = .24                 # seconds of speech that count as you talking
                while not guard.end.is_set():
                    caught = self._catch(guard, blocks, need)
                    if caught is None:
                        return
                    audio, sure, over, said = caught
                    self._tell_guard(guard, "transcribing")
                    text = self._transcribe(audio)
                    bare = re.sub(r"[^a-z]", "", text.lower())
                    # Real words go on after it has gone quiet. A scrap of sound that doesn't is
                    # easily written down as words nobody said, so only clear short ones count.
                    guess = self._certain < GUESS and bare not in SHORT_WORDS
                    if bare and bare not in NOT_WORDS and not guess and (sure or bare in SHORT_WORDS and not _own_words(text, said)):
                        self._tell_guard(guard, "said", {"text": text, "over": over})
                        with self._lock:   # what it was reading is over, unless a new answer has begun
                            if self._guard is guard:
                                self.hush()
                                self._guard = None         # so that the next one can start
                        return
                    need = min(.6, need * 1.4)       # something here sounds like talking: be less eager
                    if source is None:
                        guard.open.clear()
                        blocks.close()               # drop what came in meanwhile
                        blocks = self._mic_blocks()
                    else:
                        self._echo.forget()
                    with self._lock:
                        guard.hearing = False
                        if self._guard is guard:
                            self._held = False
                        self._tell_guard(guard, "resume")
            finally:
                if hasattr(blocks, "close"):
                    blocks.close()
        except Exception as e:             # talking over it doesn't work now; the rest does
            print(f"voice: guarding failed: {type(e).__name__}: {e}", file=sys.stderr)
        finally:
            with self._lock:
                if self._guard is guard:
                    self._guard, self._held = None, False

    def _hear_stop(self, guard, blocks) -> None:
        """Goes on reading whatever it hears, until that is "Juno, stop"."""
        audio, whole, total, checked = [], [], 0, 0
        began = spoke_at = looked = 0      # `audio` tells when you talk, `whole` tells what you say
        own = 0.0
        for block in blocks:
            if guard.end.is_set():
                return
            if not guard.open.is_set():
                self._echo.forget()
                guard.open.set()
            clean = self._echo.clean(np.asarray(block, dtype=np.float32))
            rest = np.concatenate(self._echo.rest).astype(np.float32)
            if self._saying and not self._echo.ready:
                clean = np.zeros_like(clean)
            audio.append(clean)
            whole.append(rest)
            own = max(self._echo.loud, own * .9)
            total += len(clean)
            if len(audio) * len(clean) > 2.5 * RATE:
                audio.pop(0)
                whole.pop(0)
            if total - checked < RATE // 8:
                continue
            checked = total
            recent = np.concatenate(audio[-(3 * RATE // (2 * len(clean))):])
            recent = recent[len(recent) % WINDOW:]
            if float(np.abs(recent[-RATE // 2:]).max()) >= .003:
                last = self._vad(recent).ravel()[-14:] >= .35
                piece = recent[-14 * WINDOW:].reshape(-1, WINDOW)[-len(last):][last]
                if last.sum() * WINDOW >= .12 * RATE and math.sqrt(float((piece ** 2).mean())) >= max(.002, .04 * own):
                    spoke_at = total
                    began = began or total
            if not began:
                continue
            # Looks when you pause, and now and then while you go on.
            over = total - spoke_at > .15 * RATE
            if over or total - max(began, looked) >= .5 * RATE:
                looked = total
                since = -(int(total - began + .7 * RATE) // len(clean))      # only this talking, not what came before
                named = re.search(r"\bjun", self._said, re.I)                 # then it could be its own voice
                for heard in (whole, audio):       # either may be the clearer one
                    text = self._transcribe(np.concatenate(heard[since:]), quick=True)
                    meant = STOP.search(text) or (over and not named and CALLED.fullmatch(text))
                    if meant:
                        break
                if meant and not STOP.search(self._said):
                    self._tell_guard(guard, "said", {"text": "Juno, stop", "over": self._saying})
                    with self._lock:
                        if self._guard is guard:
                            self.hush()
                            self._guard = None
                    return
                if over:
                    began = looked = 0

    def _tell_guard(self, guard, name, value=None):
        with self._lock:
            if self._guard is guard and not guard.end.is_set():
                self._emit(name, value)

    def _catch(self, guard, blocks, need):
        """Wait for you to talk, pause the reading, and record until you stop."""
        audio = []
        checked = total = held_at = after = 0
        spoke_at = shown = own = 0         # own: how loud Juno was at the mic just now
        over = said = ""
        for block in blocks:
            if guard.end.is_set():
                return None
            if not guard.open.is_set():    # from here on it knows all that the mic hears of it
                self._echo.forget()
                guard.open.set()
            clean = self._echo.clean(np.asarray(block, dtype=np.float32))
            if self._saying and not guard.hearing and not self._echo.ready:
                clean = np.zeros_like(clean)         # can't tell its own voice from yours yet
            audio.append(clean)
            own = max(self._echo.loud, own * .9)
            total += len(clean)
            if not guard.hearing and len(audio) * len(clean) > 2 * RATE:
                audio.pop(0)
            if guard.hearing and time.monotonic() - shown >= LEVEL_EVERY:
                shown = time.monotonic()
                self._emit("level", _loudness(clean, 60, 50))
            if total - checked < RATE // 8:
                continue
            new, checked = total - checked, total
            recent = np.concatenate(audio[-(3 * RATE // (2 * len(clean))):])
            recent = recent[len(recent) % WINDOW:]
            speech = self._vad(recent).ravel() >= SPEECH + .1
            if not guard.hearing:
                last = speech[-14:]        # the last 0.45 seconds
                if last.sum() * WINDOW < need * RATE:
                    continue
                piece = recent[-14 * WINDOW:].reshape(-1, WINDOW)[-len(last):][last]
                if math.sqrt(float((piece ** 2).mean())) < max(.003, .2 * own):
                    continue               # what is left of Juno's own voice, or someone far away
                with self._lock:
                    if guard.end.is_set():
                        return None
                    guard.hearing = self._held = True
                    over, said = self._saying, self._said
                    self._emit("hearing")
                self._echo.undo()
                held_at = spoke_at = total
                continue
            fresh = speech[-max(1, new // WINDOW):]
            if fresh.any():
                spoke_at = total
                if total - held_at > HOLD_LAG * RATE:
                    after += int(fresh.sum()) * WINDOW
            sure = after > .25 * RATE      # it was silent by then, so this is you
            if total - spoke_at > (self.guard_pause if sure else .6) * RATE or total > LONGEST * RATE:
                return np.concatenate(audio), sure, over, said
        return None

    # ---- reading aloud ----
    def say(self, text: str | Iterable[str]) -> threading.Thread:
        """Read aloud in the background. Replaces anything being read."""
        with self._lock:
            self._talk += 1
            self._reading += 1
            mine = self._last_say = self._talk
        t = threading.Thread(target=self._say, args=([text] if isinstance(text, str) else text, mine),
                             daemon=True)
        t.start()
        return t

    def hush(self) -> None:
        with self._lock:
            self._talk += 1
            self._held = False

    def _say(self, tokens, mine):
        current = lambda: self._talk == mine and not self._closed
        ready: queue.Queue = queue.Queue(maxsize=3)

        def put(item):
            while current():
                try:
                    ready.put(item, timeout=.1)
                    return
                except queue.Full:
                    pass

        def prepare():
            try:
                self._load_mouth()
                sentences = _sentences(tokens)
                for sentence in sentences if self._card else _quick_start(sentences):
                    for words in _short(speakable(sentence)):
                        if not current():
                            return
                        if words:
                            put((*self._create(words), words))
                put(None)
            except Exception as e:
                put(e)

        started, mood, shown = False, "", 0.0
        out, far = None, self.far
        try:
            threading.Thread(target=prepare, daemon=True).start()
            while current():
                try:
                    item = ready.get(timeout=.1)
                except queue.Empty:
                    continue
                if item is None:
                    break
                if isinstance(item, Exception):
                    raise item
                audio, rate, words = item
                if not len(audio):
                    continue
                if out is None:
                    out = _Far(rate, self._emit) if far else _Silence(rate) if self._silent else self._open(
                        "OutputStream", device=self.speaker, channels=1, samplerate=rate, dtype="float32", latency=AHEAD)
                    self._wait_for_mic()
                    out.start()
                if not started:
                    started = True
                    self._emit("speaking")
                self._saying = re.sub(SOUNDS, "", words).strip()
                self._said = f"{self._said} {self._saying}"[-400:]
                if _mood(words) != mood:
                    mood = _mood(words)
                    self._emit("mood", mood)
                step = rate // 20          # short pieces, so hush() acts at once
                own = _for_ears(audio, rate)
                i, told, knows = 0, 0, None          # told: how much of this the guard `knows` has been given
                while i < len(audio):
                    if self._held and current():
                        out.abort()        # quiet at once
                        self._echo.forget()
                        knows = None
                        while self._held and current():
                            time.sleep(.02)
                        self._wait_for_mic()
                        if current():
                            out.start()    # and on from what the speakers dropped
                            i = max(0, i - int(AHEAD * rate))
                    if not current():
                        break
                    part = audio[i:i + step]
                    guard = self._guard
                    if guard and guard.open.is_set():    # so that it can tell its own voice from yours
                        if knows is not guard:
                            knows, told = guard, i * RATE // rate
                        upto = (i + step) * RATE // rate + int(EARLY * RATE)
                        self._echo.played(own[told:upto])
                        told = max(told, min(upto, len(own)))
                    else:
                        knows = None
                    if time.monotonic() - shown >= LEVEL_EVERY and not self._held:
                        shown = time.monotonic()
                        self._emit("level", _loudness(part, 42, 32))
                    out.write(part.reshape(-1, 1))
                    i += step
            self._saying = ""
            if out is not None:
                out.stop() if current() else out.abort()
        except Exception as e:
            print(f"voice: reading failed: {type(e).__name__}: {e}", file=sys.stderr)
            self._emit("error", "Juno couldn't read the answer aloud.")
        finally:
            if out is not None and not self._silent and not far:
                self._shut(out)
            with self._lock:
                self._reading -= 1
            if mine == self._last_say and not self.listening:
                self._emit("idle")

    def close(self) -> None:
        self.wake(False)
        self.cancel()
        self.hush()
        self._closed = True


# ---- as a program ----
def serve(args) -> None:
    # Libraries sometimes print. Keep the real stdout for events, send the rest to stderr.
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    lock = threading.Lock()
    field = {"level": "value", "mood": "value", "text": "text", "error": "message"}

    def send(event, value=None):
        line = {"event": event}
        if isinstance(value, dict):
            line.update(value)
        elif event in field:
            line[field[event]] = value
        with lock:
            try:
                out.write(json.dumps(line, ensure_ascii=False) + "\n")
                out.flush()
            except OSError:                # Juno has gone
                os._exit(0)

    voice = Voice(send, models=args.models, voice=args.voice, threads=args.threads, silent=args.silent, card=not args.no_card)
    pieces: queue.Queue | None = None      # the answer being read, while it is written
    skip = False                           # after hush, ignore the rest of that answer

    def number(order, name, usual):
        try:
            return min(60.0, max(.5, float(order[name])))
        except (KeyError, TypeError, ValueError):
            return usual

    def finish_pieces():
        nonlocal pieces
        if pieces is not None:
            pieces.put(None)
            pieces = None

    send("ready")
    threading.Thread(target=voice._load_ears, daemon=True).start()
    for raw in sys.stdin.buffer:
        try:
            order = json.loads(raw.decode("utf-8"))
            do = order["do"]
        except (ValueError, KeyError, TypeError):
            print("voice: ignored a line that isn't an order", file=sys.stderr)
            continue
        if do in ("say", "start"):         # said every time, so that this PC's mic is never opened by mistake
            voice.far = order.get("far") is True
        if do == "say":
            if skip:
                continue
            if pieces is None:
                pieces = queue.Queue()
                voice.say(iter(pieces.get, None))
            pieces.put(str(order.get("text") or ""))
        elif do == "say_end":
            skip = False
            finish_pieces()
        elif do in ("hush", "start"):
            skip = skip or pieces is not None
            voice.hush()
            finish_pieces()
            if do == "start":
                voice.start(patience=number(order, "wait", GIVE_UP), pause=number(order, "pause", PAUSE), talk=order.get("answer") is True)
                threading.Thread(target=voice._warm_mouth, daemon=True).start()   # the answer is read aloud
        elif do == "set":
            name = str(order.get("voice") or voice.voice)
            if re.fullmatch(r"[FM]\d|[a-z]{2}_[a-z]+", name):
                voice.voice = name
            voice.speed = min(1.5, number(order, "speed", voice.speed))
            voice.wake(order.get("wake") is True)
        elif do == "guard":
            voice.guard_pause = number(order, "pause", PAUSE)
            voice.guard(stop_only=order.get("stop_only") is True)
        elif do == "guard_off":
            voice.unguard()
        elif do == "stop":
            voice.stop()
        elif do == "feed":
            voice.feed(base64.b64decode(str(order.get("pcm") or "")))
        elif do == "cancel":
            voice.cancel()
            voice.far = order.get("far") is True
        elif do == "close":
            break
        else:
            print("voice: unknown order", file=sys.stderr)
    voice.close()
    time.sleep(.15)                        # let the mic and speakers close
    os._exit(0)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Voice helper for Juno")
    ap.add_argument("--serve", action="store_true", required=True)
    ap.add_argument("--models")
    ap.add_argument("--voice", default="F4")
    ap.add_argument("--no-card", action="store_true", help="read aloud on the processor")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--silent", action="store_true", help="keep the timing but make no sound (tests)")
    serve(ap.parse_args())
