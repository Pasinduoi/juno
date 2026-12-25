"""Voice for Juno: desktop mic to text, and replies read aloud. All on this PC.

As a program, which is how Juno runs it (one JSON object per line, UTF-8):

    python voice.py --serve [--models DIR] [--voice bf_emma] [--threads 4]

    in:  {"do":"start"} {"do":"stop"} {"do":"cancel"} {"do":"hush"} {"do":"close"}
         {"do":"say","text":"..."} for each piece as it is written, then {"do":"say_end"}
    out: {"event":"ready"|"listening"|"transcribing"|"nothing_heard"|"speaking"|"idle"}
         {"event":"level","value":0.4} {"event":"text","text":"..."} {"event":"error","message":"..."}

It exits when stdin closes. Notes for debugging go to stderr, never to stdout, and
never include what was said. The mic is open only while listening, and sound is
kept in memory only. Everything runs on the processor: the model fills the
graphics card. Nothing is downloaded; DIR (default: models, next to this file)
must hold whisper/ and kokoro/.
"""
from __future__ import annotations

import json
import math
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

RATE = 16000          # what Whisper and the speech detector expect
WINDOW = 512          # samples per speech-detector step
PAUSE = 1.6           # seconds of quiet that end a recording
GIVE_UP = 8.0         # seconds to wait for the first word
LONGEST = 60.0
LEVEL_EVERY = 1 / 15   # seconds between level events
SPEECH = 0.5          # detector probability that counts as speech
LEAST_SPEECH = 0.25   # seconds; Whisper invents words from clips with less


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
    text = re.sub(r"[*_`#|~]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text if re.search(r"\w", text) else ""


class _Silence:
    """Stands in for the speakers in tests: same timing, no sound."""
    def __init__(self, rate): self.rate = rate
    def start(self): pass
    def write(self, audio): time.sleep(len(audio) / self.rate)
    def stop(self): pass
    def abort(self): pass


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
        self.writing = False               # the mic is closed, Whisper is working
        self.over = False                  # "idle" has been sent; say nothing more
        self.thread: threading.Thread | None = None


class Voice:
    def __init__(self, on_event: Callable[[str, object], None], *,
                 models: str | Path | None = None, voice: str = "bf_emma",
                 language: str = "en", threads: int = 4, silent: bool = False,
                 mic: int | str | None = None, speaker: int | str | None = None):
        self._emit_to = on_event
        self._models = Path(models or Path(__file__).resolve().parent / "models")
        self._threads, self._language, self._silent = threads, language, silent
        self.voice, self.mic, self.speaker = voice, mic, speaker
        self._lock = threading.RLock()
        self._model_lock = threading.Lock()
        self._whisper = self._kokoro = self._vad = None
        self._take: _Take | None = None    # the current recording
        self._talk = 0                     # goes up whenever reading should change or stop
        self._last_say = 0
        self._audio_lock = threading.Lock()
        self._streams = 0
        self._closed = False

    # ---- models ----
    def warm(self) -> None:
        """Load everything ahead of time; otherwise it loads on first use."""
        self._load_ears()
        self._load_mouth()

    def _load_ears(self):
        with self._model_lock:
            if self._whisper is None:
                from faster_whisper import WhisperModel
                from faster_whisper.vad import get_vad_model
                self._vad = get_vad_model()
                self._whisper = WhisperModel(str(self._models / "whisper"), device="cpu",
                                             compute_type="int8", cpu_threads=self._threads,
                                             local_files_only=True)

    def _load_mouth(self):
        with self._model_lock:
            if self._kokoro is None:
                import onnxruntime as ort
                from kokoro_onnx import Kokoro
                options = ort.SessionOptions()
                options.intra_op_num_threads = self._threads
                options.enable_cpu_mem_arena = False      # far less memory, same speed
                session = ort.InferenceSession(str(self._models / "kokoro" / "kokoro-v1.0.onnx"),
                                               options, providers=["CPUExecutionProvider"])
                self._kokoro = Kokoro.from_session(
                    session, str(self._models / "kokoro" / "voices-v1.0.bin"))

    def _accent(self):
        return "en-gb" if self.voice.startswith("b") else "en-us"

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
              pause: float = PAUSE) -> bool:
        """Start listening. False if it already is. `source` replaces the mic in tests."""
        self.hush()                        # or it would hear itself
        last = self._take
        if last and last.drop and last.thread is not threading.current_thread():
            last.thread.join(1)            # cancelled a moment ago: let the mic close
        with self._lock:
            if self._closed or self._take is not None:
                return False
            take = self._take = _Take()
            take.patience, take.pause = patience, pause
            take.thread = threading.Thread(target=self._listen, args=(take, source), daemon=True)
            take.thread.start()
            return True

    def stop(self) -> None:
        if take := self._take:
            take.end.set()

    def cancel(self) -> None:
        with self._lock:
            if take := self._take:
                take.drop = True
                take.end.set()
                if take.writing:           # Whisper can't be interrupted, so leave it behind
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

    def _listen(self, take, source):
        try:
            loader = threading.Thread(target=self._load_ears, daemon=True)
            loader.start()                 # record at once, even while models load
            audio, spoke_at, checked, total, shown = [], None, 0, 0, 0.0
            blocks = iter(source if source is not None else self._mic_blocks())
            for block in blocks:
                if total == 0:
                    self._tell(take, "listening")
                audio.append(np.asarray(block, dtype=np.float32))
                total += len(block)
                if len(block) and time.monotonic() - shown >= LEVEL_EVERY:
                    shown = time.monotonic()
                    loud = float(np.sqrt((audio[-1] ** 2).mean()))
                    self._emit("level", round(min(1.0, max(0.0, (20 * math.log10(loud + 1e-6) + 60) / 50)), 2))
                if take.end.is_set() or total > (LONGEST + take.patience) * RATE:
                    break
                if self._vad is None or total - checked < RATE // 4:
                    continue
                checked = total
                recent = np.concatenate(audio[-(3 * RATE // max(1, len(block)) + 1):])
                recent = recent[len(recent) % WINDOW:]
                hits = np.flatnonzero(self._vad(recent).ravel() >= SPEECH)
                if len(hits):
                    spoke_at = total - (len(recent) - (int(hits[-1]) + 1) * WINDOW)
                if spoke_at is not None and total - spoke_at > take.pause * RATE:
                    break
                if spoke_at is None and total > take.patience * RATE:
                    break
            if hasattr(blocks, "close"):
                blocks.close()             # let go of the mic before the slow part
            if not audio or not self._tell(take, "transcribing"):
                return
            loader.join()
            text = self._transcribe(np.concatenate(audio))
            self._tell(take, "text" if text else "nothing_heard", text or None)
        except Exception as e:             # shown in the app, never a crash
            print(f"voice: listening failed: {type(e).__name__}: {e}", file=sys.stderr)
            self._tell(take, "error", "Juno couldn't use the microphone. Check that one is plugged in "
                                      "and that Windows lets desktop apps use it.")
        finally:
            self._finish(take)

    def _transcribe(self, audio: np.ndarray) -> str:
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
        segments, _ = self._whisper.transcribe(
            audio, language=self._language, beam_size=1, condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments
                        if not (s.no_speech_prob > .6 and s.avg_logprob < -.7)).strip()

    # ---- reading aloud ----
    def say(self, text: str | Iterable[str]) -> threading.Thread:
        """Read aloud in the background. Replaces anything being read."""
        with self._lock:
            self._talk += 1
            mine = self._last_say = self._talk
        t = threading.Thread(target=self._say, args=([text] if isinstance(text, str) else text, mine),
                             daemon=True)
        t.start()
        return t

    def hush(self) -> None:
        with self._lock:
            self._talk += 1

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
                for sentence in _quick_start(_sentences(tokens)):
                    if not current():
                        return
                    if words := speakable(sentence):
                        audio, rate = self._kokoro.create(words, voice=self.voice, speed=1.05,
                                                          lang=self._accent())
                        put((np.asarray(audio, dtype=np.float32), rate))
                put(None)
            except Exception as e:
                put(e)

        started = False
        out = None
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
                audio, rate = item
                if out is None:
                    out = _Silence(rate) if self._silent else self._open(
                        "OutputStream", device=self.speaker, channels=1, samplerate=rate, dtype="float32")
                    out.start()
                if not started:
                    started = True
                    self._emit("speaking")
                step = rate // 20          # short pieces, so hush() acts at once
                for i in range(0, len(audio), step):
                    if not current():
                        break
                    out.write(audio[i:i + step].reshape(-1, 1))
            if out is not None:
                out.stop() if current() else out.abort()
        except Exception as e:
            print(f"voice: reading failed: {type(e).__name__}: {e}", file=sys.stderr)
            self._emit("error", "Juno couldn't read the answer aloud.")
        finally:
            if out is not None and not self._silent:
                self._shut(out)
            if mine == self._last_say and not self.listening:
                self._emit("idle")

    def close(self) -> None:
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
    field = {"level": "value", "text": "text", "error": "message"}

    def send(event, value=None):
        line = {"event": event}
        if event in field:
            line[field[event]] = value
        with lock:
            try:
                out.write(json.dumps(line, ensure_ascii=False) + "\n")
                out.flush()
            except OSError:                # Juno has gone
                os._exit(0)

    voice = Voice(send, models=args.models, voice=args.voice, threads=args.threads, silent=args.silent)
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
                voice.start(patience=number(order, "wait", GIVE_UP), pause=number(order, "pause", PAUSE))
                if order.get("answer"):    # it will be answered aloud, so have the voice ready
                    threading.Thread(target=voice._load_mouth, daemon=True).start()
        elif do == "stop":
            voice.stop()
        elif do == "cancel":
            voice.cancel()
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
    ap.add_argument("--voice", default="bf_emma")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--silent", action="store_true", help="keep the timing but make no sound (tests)")
    serve(ap.parse_args())
