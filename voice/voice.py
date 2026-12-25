"""Voice for Juno: desktop mic to text, and replies read aloud. All on this PC.

As a program, which is how Juno runs it (one JSON object per line, UTF-8):

    python voice.py --serve [--models DIR] [--voice F4] [--threads 4]

    in:  {"do":"start"} {"do":"stop"} {"do":"cancel"} {"do":"hush"} {"do":"close"}
         {"do":"say","text":"..."} for each piece as it is written, then {"do":"say_end"}
         {"do":"set","voice":"F4","speed":1.05} from the next answer on
    out: {"event":"ready"|"listening"|"transcribing"|"nothing_heard"|"speaking"|"idle"}
         {"event":"level","value":0.4} {"event":"text","text":"..."} {"event":"error","message":"..."}

It exits when stdin closes. Notes for debugging go to stderr, never to stdout, and
never include what was said. The mic is open only while listening, and sound is
kept in memory only. Nothing is downloaded; DIR (default: models, next to this
file) must hold whisper/ and supertonic/ or kokoro/.

Listening runs on the processor. Reading aloud runs on an NVIDIA card (about 0.5 GB)
when NVIDIA's files are here, which Unsloth Desktop brings, and else on the processor.
Voices F1-F5 and M1-M5 are Supertonic 3, which can also <laugh>, <sigh> and <breath>;
names like bf_emma are Kokoro.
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
import unicodedata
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
SPEED = 1.05
LONGEST_PIECE = 260    # characters prepared at once
QUIET_BEFORE, QUIET_AFTER = .04, .22   # seconds of silence kept around a sentence
SOUNDS = r"<(?:laugh|sigh|breath)>"
CUDA_FILES = [Path.home() / ".unsloth/studio/unsloth_studio/Lib/site-packages/torch/lib"]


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


def _cuda_folder() -> Path | None:
    """Where NVIDIA's files are, if the graphics card can be used."""
    import onnxruntime as ort
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        return None
    return next((f for f in CUDA_FILES if (f / "cudnn64_9.dll").is_file() and (f / "cublasLt64_13.dll").is_file()), None)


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
        self._folder, self._styles = folder, {}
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
        style, rhythm = self._style(voice)
        ids = self._ids(words)
        mask = np.ones((1, 1, ids.shape[1]), np.float32)
        seconds = self._length.run(None, {"text_ids": ids, "style_dp": rhythm, "text_mask": mask})[0] / speed
        text = self._text.run(None, {"text_ids": ids, "style_ttl": style, "text_mask": mask})[0]
        samples = int(seconds[0] * self.rate)
        size = max(1, -(-samples // self._step))
        sound = np.random.randn(1, self._depth, size).astype(np.float32)
        steps = 8 if fast else 5           # more steps sound better; the processor has time for 5
        for i in range(steps):
            sound = self._sound.run(None, {
                "noisy_latent": sound, "text_emb": text, "style_ttl": style, "text_mask": mask,
                "latent_mask": np.ones((1, 1, size), np.float32),
                "current_step": np.array([i], np.float32), "total_step": np.array([steps], np.float32)})[0]
        return self._wave.run(None, {"latent": sound})[0][0][:samples], self.rate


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
                 models: str | Path | None = None, voice: str = "F4", speed: float = SPEED, card: bool = True,
                 language: str = "en", threads: int = 4, silent: bool = False,
                 mic: int | str | None = None, speaker: int | str | None = None):
        self._emit_to = on_event
        self._models = Path(models or Path(__file__).resolve().parent / "models")
        self._threads, self._language, self._silent = threads, language, silent
        self.voice, self.speed, self.mic, self.speaker = voice, speed, mic, speaker
        self._card = card                  # try the graphics card
        self._lock = threading.RLock()
        self._model_lock = threading.Lock()
        self._whisper = self._mouth = self._vad = None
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
                sentences = _sentences(tokens)
                for sentence in sentences if self._card else _quick_start(sentences):
                    for words in _short(speakable(sentence)):
                        if not current():
                            return
                        if words:
                            put(self._create(words))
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
                if not len(audio):
                    continue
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

    voice = Voice(send, models=args.models, voice=args.voice, threads=args.threads, silent=args.silent, card=not args.no_card)
    pieces: queue.Queue | None = None      # the answer being read, while it is written
    skip = False                           # after hush, ignore the rest of that answer

    def number(order, name, usual):
        try:
            return min(60.0, max(.5, float(order[name])))
        except (KeyError, TypeError, ValueError):
            return usual

    def warm():
        try:
            voice._load_mouth()
        except Exception as e:             # reported when there is something to read
            print(f"voice: loading failed: {type(e).__name__}", file=sys.stderr)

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
                threading.Thread(target=warm, daemon=True).start()   # the answer is read aloud
        elif do == "set":
            name = str(order.get("voice") or voice.voice)
            if re.fullmatch(r"[FM]\d|[a-z]{2}_[a-z]+", name):
                voice.voice = name
            voice.speed = min(1.5, number(order, "speed", voice.speed))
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
    ap.add_argument("--voice", default="F4")
    ap.add_argument("--no-card", action="store_true", help="read aloud on the processor")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--silent", action="store_true", help="keep the timing but make no sound (tests)")
    serve(ap.parse_args())
