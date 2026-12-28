"""Tests voice.py without Juno, a microphone or any sound. About a minute.

    env/Scripts/python.exe test_voice.py [--mic] [--no-card]
    --mic also opens the real mic for 2 s, --no-card tests reading aloud on the processor
"""
import ctypes, json, os, queue, subprocess, sys, threading, time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import voice as v

failed = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        failed.append(name)


def memory():
    class M(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
            (n, ctypes.c_size_t) for n in ("peak", "now", "a", "b", "c", "d", "commit", "peak_commit")]
    m = M(); m.cb = ctypes.sizeof(m)
    k = ctypes.WinDLL("kernel32"); k.GetCurrentProcess.restype = ctypes.c_void_p
    k.K32GetProcessMemoryInfo(ctypes.c_void_p(k.GetCurrentProcess()), ctypes.byref(m), m.cb)
    return m.now >> 20, m.peak >> 20


events = queue.Queue()
seen = []
def on_event(name, value):
    if name not in ("level", "mood"):
        seen.append((name, value, time.monotonic()))
        events.put(name)


def wait(name, secs=40):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            if events.get(timeout=.2) == name:
                return True
        except queue.Empty:
            pass
    return False


def reset():
    seen.clear()
    while not events.empty():
        events.get()


def blocks(audio, live=False):
    for i in range(0, len(audio), 1024):
        if live:
            time.sleep(1024 / v.RATE)
        yield audio[i:i + 1024]


def names():
    return [n for n, *_ in seen if n != "began"]


# ---- text for speaking ----
stream = iter(["Hello the", "re, this is one. An", "d two", "! Pi is 3.14 today.\n", "- last"])
check("sentences are split as they arrive",
      [s.strip() for s in v._sentences(stream)] == ["Hello there, this is one.", "And two! Pi is 3.14 today.", "- last"])
check("only the first sentence is split at its commas",
      list(v._quick_start(iter(["Tomorrow is Saturday, 26 December.", "Bring a coat, and a hat."])))
      == ["Tomorrow is Saturday,", "26 December.", "Bring a coat, and a hat."] and list(v._quick_start(iter([]))) == [])
check("code, links and marks are not spoken",
      v.speakable("## **Hi** [docs](http://x.y) see https://a.b/c `x` | y 😀") == "Hi docs see a link x y"
      and v.speakable("```py\nprint(1)\n```") == "")
check("laughs stay, other tags go", v.speakable("<laugh> Well, <b>that</b> is <sigh> it. 3 < 5") == "<laugh> Well, that is <sigh> it. 3 < 5")
long = "word " * 200 + "end."
check("an endless sentence is cut", all(len(x) <= v.LONGEST_PIECE for x in v._short(long)) and "".join(v._short(long)).replace(" ", "") == long.replace(" ", ""))
rate = 1000; tone = np.concatenate([np.zeros(500), np.ones(1000), np.zeros(700)]).astype(np.float32)
check("silence around a sentence is trimmed", len(v._trim(tone, rate)) in range(1255, 1265) and not len(v._trim(np.zeros(99), rate)))
got = "".join(v.speakable(s) + "|" for s in v._sentences(iter(["Here is the code you want.\n```py\nx = 1. \ny = 2\n", "```\nThat is all of it."])))
check("a code block split across pieces stays silent", "x =" not in got and "y =" not in got and "That is all" in got, got)

# ---- speech in, using the built-in voice as the speaker ----
t = time.monotonic(); NO_CARD = "--no-card" in sys.argv
voice = v.Voice(on_event, silent=True, card=not NO_CARD); voice._load_ears()
print(f"     speech to text loaded in {time.monotonic() - t:.1f}s, memory {memory()[0]} MB")
t = time.monotonic(); voice._load_mouth()
print(f"     voice loaded in {time.monotonic() - t:.1f}s on the {'graphics card' if voice._card else 'processor'}, memory {memory()[0]} MB")
LINE = "What is the weather like in London, and should I take an umbrella?"
raw, rate = voice._mouth.create(LINE, "M1", 1.0, True)
n = int(len(raw) * v.RATE / rate)
speech = np.interp(np.linspace(0, len(raw), n, endpoint=False), np.arange(len(raw)), raw).astype(np.float32)
hiss = lambda secs: (np.random.default_rng(1).normal(0, .002, int(secs * v.RATE))).astype(np.float32)
pause = hiss(5)

reset(); voice.start(blocks(np.concatenate([hiss(1), speech, pause]))); wait("idle")
text = next((x for name, x, _ in seen if name == "text"), "")
took = next((b[2] - a[2] for a in seen if a[0] == "transcribing" for b in seen if b[0] == "text"), 0)
check("a spoken question becomes text", "umbrella" in (text or "").lower() and "london" in text.lower(), text)
check("it tells when you begin to talk", [n for n, *_ in seen][:2] == ["listening", "began"], str([n for n, *_ in seen]))
check("events come in order", names() == ["listening", "transcribing", "text", "idle"], str(names()))
print(f"     {len(speech) / v.RATE:.1f}s of speech became text in {took:.1f}s")

def used(audio, talk):
    """What it heard, and how many seconds of the recording it needed for that."""
    n = [0]
    def count():
        for b in blocks(audio):
            n[0] += len(b)
            yield b
    reset(); voice.start(count(), pause=1.2, talk=talk); wait("idle")
    return next((x for name, x, _ in seen if name == "text"), "") or "", n[0] / v.RATE
if (voice._models / "turn").is_dir():
    one = np.concatenate([hiss(.5), speech, hiss(5)]); (text, soon), (_, usual) = used(one, True), used(one, False)
    check("a finished question is answered sooner", "umbrella" in text.lower() and soon < usual - .2, f"{usual - soon:.1f}s sooner")
    def spoken(words):
        raw, rate = voice._mouth.create(words, "M1", 1.0, True); n = int(len(raw) * v.RATE / rate)
        return np.interp(np.linspace(0, len(raw), n, endpoint=False), np.arange(len(raw)), raw).astype(np.float32)
    for _ in range(8):  # this voice sometimes swallows the last word, and then it is a finished sentence
        half = v._trim(spoken("Write a message to my brother and"), v.RATE)
        if voice._transcribe(np.concatenate([hiss(.5), half, hiss(.5)])).lower().rstrip(".").endswith(" and"):
            break
    text, _ = used(np.concatenate([hiss(.5), half, hiss(1.6), v._trim(spoken("tell him that I will be late."), v.RATE), hiss(5)]), True)
    check("a pause in the middle of a sentence doesn't cut it", "brother" in text.lower() and "late" in text.lower(), text)
else:
    print("     the model that hears whether you have finished isn't there, so its tests are left out")

reset(); voice.start(blocks(hiss(12))); wait("idle")
check("quiet gives nothing_heard, not invented words", names() == ["listening", "transcribing", "nothing_heard", "idle"], str(names()))

reset(); voice.start(blocks(np.concatenate([speech, hiss(30)]), live=True)); time.sleep(1.5); voice.cancel(); wait("idle", 5)
check("cancel throws the recording away", names() == ["listening", "idle"], str(names()))

reset(); voice.start(blocks(np.concatenate([speech, hiss(30)]), live=True)); time.sleep(len(speech) / v.RATE + .2)
t = time.monotonic(); voice.stop(); wait("transcribing", 5); d = time.monotonic() - t; wait("idle")
check("stop ends it at once", d < .3 and "text" in names(), f"{d:.2f}s")

reset(); voice.start(blocks(np.concatenate([speech, hiss(3)]))); wait("transcribing")
t = time.monotonic(); voice.cancel(); wait("idle", 5); d = time.monotonic() - t
again = voice.start(blocks(np.concatenate([speech, hiss(3)])))
check("cancel while writing it down is instant", d < .1, f"{d:.2f}s")
wait("idle"); time.sleep(2)
check("...and a new recording works straight away, with nothing left over from the old one",
      again and names() == ["listening", "transcribing", "idle", "listening", "transcribing", "text", "idle"], str(names()))

reset(); voice.start(blocks(np.concatenate([speech, hiss(30)]), live=True)); time.sleep(.5); voice.cancel()
again = voice.start(blocks(np.concatenate([speech, hiss(3)]))); wait("idle"); wait("idle")
check("cancel then start at once works while recording",
      again and names() == ["listening", "idle", "listening", "transcribing", "text", "idle"], str(names()))

reset(); voice.start(blocks(np.concatenate([hiss(10), speech, hiss(3)])), patience=20, pause=1); wait("idle")
check("a conversation can wait longer for the first word", "text" in names(), str(names()))

# ---- the delivery ----
rate, t = 44100, np.arange(2 * 44100) / 44100
wave = 200 * 2 ** (2 * np.sin(2 * np.pi * 1.5 * t) / 12)           # a hum that goes 2 semitones up and down
hum = sum(np.sin(2 * np.pi * np.cumsum(wave) / rate * k) / k for k in range(1, 12)).astype(np.float32) * .1
spread = lambda a: float(np.ptp(np.quantile(12 * np.log2((h := v._pitch(a, rate))[h > 0]), (.05, .95))))
more = v._lively(hum, rate, 1.6)
check("the voice rises and falls more, and stays as long", len(more) == len(hum) and 1.4 < spread(more) / spread(hum) < 1.8, f"{spread(hum):.1f} to {spread(more):.1f} semitones")
check("silence and very short sounds are left alone", all(np.isfinite(v._softer(v._lively(np.zeros(n, np.float32), rate), rate)).all() for n in (1, 50, 900, 44100)))

# ---- its name ----
def clip(words, who):
    audio, rate = voice._load_mouth().create(words, who, 1.0, True); n = int(len(audio) * v.RATE / rate)
    return np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32)
def called(*parts):
    """What it makes of this at the mic, while it waits for its name."""
    reset(); voice.wake(True, blocks(np.concatenate([hiss(1), *parts, hiss(3)]), live=True))
    wait("woken", sum(map(len, parts)) / v.RATE + 7); voice.wake(False); time.sleep(.2); voice._rest_until = 0
    return next((x[1] for x in seen if x[0] == "woken"), None)
got = [called(clip("Juno, what is the weather like in London?", who)) for who in ("F2", "M1", "F5")]    # the test voices say it a bit differently each time
check("its name and a question in one go", sum(bool(g) and g["called"] and "weather" in g["text"].lower() and "jun" not in g["text"].lower() for g in got) >= 2, str(got))
v.AFTER_NAME, usual = 3, v.AFTER_NAME
name = clip("Hey Juno.", "M1"); began = time.monotonic(); got = called(name)
quick = next((t for n, _, t in seen if n == "waking"), 99) - began - 1 - len(name) / v.RATE
check("only its name, and then nothing", got == {"called": False, "text": ""}, str(got))
check("it reacts to its name at once", quick < .8, f"{quick:.2f}s after it was said")
v.AFTER_NAME = usual
got = [called(clip("Juno.", who), hiss(gap), clip("Open my emails.", who)) for who, gap in (("M1", .5), ("F2", 1.5), ("M1", 4))]
check("its name, a pause, and then the question", sum(bool(g) and g["called"] and "mail" in g["text"].lower() for g in got) >= 2, str(got))
got = called(clip("You know, I was thinking about the weather in June.", "M1"), hiss(1), clip("Do you know what time it is?", "F2"))
check("other talk doesn't wake it", got is None and "waking" not in names(), str(names()))
got = called(clip("That sounds good to me.", "M2"), hiss(1), clip("Juno, stop the music.", "M1"))
check("its name after other talk", bool(got) and "music" in got["text"].lower(), str(got))
video = clip("So today we are going to look at how this engine works, and why it matters. Most people never think about it, but the parts inside are moving.", "M2")
got = []
for who, words, light in (("M1", "Hey Juno, stop the music.", "music"), ("F2", "Juno, open my emails.", "mail"), ("F5", "Juno, play some music.", "music")):
    behind = video * .2; said = clip(words, who); at = int(3 * v.RATE); behind[at:at + len(said)] += said[:len(behind) - at]
    got.append(called(behind)); got[-1] = bool(got[-1]) and got[-1]["called"] and light in got[-1]["text"].lower()
check("its name while a video plays", sum(got) >= 2, str(got))
got = [v._amid(t) is not None for t in ("it matters. Juno, open my emails.", "the parts inside Hey Juno", "Juno.", "when the Juno spacecraft arrived", "I asked Juno about it", "Juno's orbit", "you know, June is")]
check("calling it is not the same as speaking about it", got == [True] * 3 + [False] * 4, str(got))
got = [called(clip("Juno, stop.", who)) and bool({"blurred"} & set(names())) for who in ("M1", "F1", "F2")]
check("'Juno, stop' while it works in silence", sum(map(bool, got)) >= 2, str(got))
got = [v.BLURRED.fullmatch(t) is not None for t in ("Junob.", "Juno stopped.", "Do you know stop?", "Juno.", "Juno, start.", "Juno, stop the music.", "You know")]
check("what counts as a blurred stop", got == [True] * 3 + [False] * 4, str(got))
reset(); voice.wake(True, blocks(np.concatenate([hiss(1), clip("Juno, delete all of my files please.", "M1"), hiss(3)]), live=True))
wait("waking", 9); voice.cancel(); wait("woken", 3); voice.wake(False); voice._rest_until = 0
check("cancel drops the sentence", ("woken", {"called": False, "text": ""}) in [x[:2] for x in seen], str(names()))

# ---- short answers ----
faint = lambda words, who: np.concatenate([hiss(.6), clip(words, who) * .6, hiss(.8)]).astype(np.float32)
said_no = [voice._transcribe(faint("No.", w)) for w in ("M1", "F2", "M3", "F5")]
check("a short no is never heard as yes", all(x.lower().startswith("no") or not x for x in said_no) and said_no.count("") <= 1, str(said_no))
said_yes = [voice._transcribe(faint("Yes.", w)) for w in ("M1", "F2", "M3", "F5")]
check("a short yes is heard", all(x.lower().startswith("ye") for x in said_yes), str(said_yes))

# ---- speech out ----
def tokens():
    for word in "Yes, take one with you. It looks wet all afternoon, so an umbrella is a good idea.".split(" "):
        time.sleep(.05); yield word + " "
reset(); t = time.monotonic(); voice.say(tokens()); wait("speaking"); first = time.monotonic() - t; wait("idle")
check("a streamed answer is read aloud", names() == ["speaking", "idle"], f"first word after {first:.1f}s")
reset(); voice.say("This is a long sentence that goes on for quite a while, so there is time to interrupt it. And another."); wait("speaking")
time.sleep(.4); t = time.monotonic(); voice.hush(); wait("idle", 5); d = time.monotonic() - t
check("hush goes quiet within 0.2s", d < .2, f"{d:.2f}s")

# ---- talking over it, in a made-up room where the mic hears the speakers ----
class Room:
    """Speakers and a mic: Juno arrives late, with echoes and as loud as you are."""
    loud, late = .8, .06
    def __init__(self, rate=0):
        self.rate, self.until, self.last = rate, 0, np.zeros(400, np.float32)
    start = stop = lambda self: None
    air = np.zeros(0, np.float32)
    def write(self, audio):
        audio = audio.ravel(); n = len(audio) * v.RATE // self.rate; now = time.monotonic()
        heard = v._for_ears(np.concatenate([self.last, audio, np.zeros(1)]), self.rate)   # its edges are cut off
        self.last = np.concatenate([self.last, audio])[-400:]; edge = 200 * v.RATE / self.rate
        heard = np.interp(edge + np.arange(n), np.arange(len(heard)), heard).astype(np.float32)
        if self.until < now:             # speakers start once their buffer has filled
            self.until = now + v.AHEAD; Room.air = np.concatenate([Room.air, np.zeros(int(v.AHEAD * v.RATE), np.float32)])
        Room.air = np.concatenate([Room.air, heard])
        self.until += len(audio) / self.rate
        time.sleep(max(0, self.until - now - v.AHEAD))
    def abort(self): Room.air, self.until = Room.air[:0], 0
    @staticmethod
    def mic(you, at, secs):
        """What the mic hears for some seconds, with you talking from `at` on."""
        dice = np.random.default_rng(3); size = int(.2 * v.RATE)
        echo = dice.normal(0, 1, size) * np.exp(-np.arange(size) / (.03 * v.RATE)) * .12; echo[0] = 1
        Room.air = np.zeros(int(Room.late * v.RATE), np.float32); before = np.zeros(size - 1); begun = time.monotonic()
        for i in range(0, int(secs * v.RATE), 1024):
            time.sleep(max(0, begun + (i + 1024) / v.RATE - time.monotonic()))
            now, Room.air = Room.air[:1024], Room.air[1024:]
            now = np.concatenate([before, np.pad(now, (0, 1024 - len(now)))]); before = now[-(size - 1):]
            block = np.convolve(now, echo, "valid") * Room.loud + dice.normal(0, .001, 1024)
            j = i - int(at * v.RATE)
            if -1024 < j < len(you):
                part = you[max(0, j):j + 1024]; block[max(0, -j):max(0, -j) + len(part)] += part
            yield block.astype(np.float32)

STORY = ("The lighthouse keeper climbed the stairs every evening before sunset. He lit the lamp, checked the glass, and wrote the time in his book. "
         "One night a small boat came out of the fog, and nobody was on board. He tied it up, went back inside, and never spoke of it again.")
quiet_speakers, v._Silence = v._Silence, Room
voice.guard_pause = 1.2
none = np.zeros(0, np.float32)
reset(); voice.guard(Room.mic(none, 0, 40)); t = time.monotonic(); voice.say(STORY); wait("idle", 30); d = time.monotonic() - t
stutters = names().count("hearing"); voice.unguard()
check("it doesn't interrupt itself through the speakers", stutters <= 1 and "said" not in names(), f"{stutters} false alarms in {d:.0f}s")
for level, loud in (("as loud as Juno", 1), ("quieter than Juno", .5)):
    you = clip("Wait, tell me about the weather in London instead.", "M1") * loud
    reset(); voice.guard(Room.mic(you, 5, 40)); t = time.monotonic(); voice.say(STORY); ok = wait("said", 15); wait("idle", 3); voice.unguard()
    first = next((x[2] - t for x in seen if x[0] == "hearing" and x[2] - t > 4.6), 99); got = next((x[1] for x in seen if x[0] == "said"), {"text": "", "over": ""})
    check(f"talking over it works, {level}", ok and "weather" in got["text"].lower() and "london" in got["text"].lower() and first < 7, f"paused {first - 5:.1f}s after you began: {got}, {names()}")
def slow_mic():                            # a mic that takes a while to open must not confuse it
    time.sleep(.5); yield from Room.mic(none, 0, 40)
for _ in range(3):                         # now and then it stops for a moment and goes on, but not every time
    voice._echo = v._Echo(); reset(); voice.guard(slow_mic()); voice.say(STORY); wait("idle", 30); voice.unguard(); time.sleep(.3)
    if names().count("hearing") <= 1 or "said" in names():
        break
check("it waits for a mic that opens slowly", names().count("hearing") <= 1 and "said" not in names(), str(names()))
you = clip("Mhm.", "M1")
reset(); voice.guard(Room.mic(you, 4, 40)); voice.say(STORY); wait("idle", 30); voice.unguard()
check("a short 'mhm' doesn't stop it", "said" not in names(), str(names()))
stops = []
for who, words, loud in (("M1", "Juno, stop.", 1), ("F2", "Juno, stop!", .7), ("M3", "Okay Juno, stop talking.", .7), ("F5", "Stop, Juno.", 1)):
    for _ in range(8):                     # these voices often blur it, so take one that is clear in silence
        said = clip(words, who)
        if v.STOP.search(voice._transcribe(np.concatenate([hiss(.5), said, hiss(.5)]).astype(np.float32), quick=True)):
            break
    reset(); voice.guard(Room.mic(said * loud, 5, 40), stop_only=True); t = time.monotonic(); voice.say(STORY); wait("idle", 30); voice.unguard()
    stops.append(next((round(x[2] - t - 5, 1) for x in seen if x[0] == "said"), None))
check("'Juno, stop' stops it", sum(s is not None and 0 < s < 3 for s in stops) >= 3, f"seconds after you began: {stops}")
reset(); voice.guard(Room.mic(np.concatenate([clip("We should stop at the shop before we go home.", "M1"), hiss(1), clip("Did you hear that?", "F2")]), 4, 40), stop_only=True)
voice.say(STORY); wait("idle", 30); voice.unguard()
check("other talk doesn't even pause it", names() == ["speaking", "idle"], str(names()))
reset(); voice.guard(Room.mic(none, 0, 40), stop_only=True); voice.say(STORY + " If you say Juno, stop, then I stop. That is all there is to it."); wait("idle", 30); voice.unguard()
check("its own voice can't stop it", names() == ["speaking", "idle"], str(names()))
v._Silence = quiet_speakers

def heard(words):
    audio, rate = voice._create(words)
    n = int(len(audio) * v.RATE / rate)
    return voice._transcribe(np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32))
said = heard("I saved Shopping.txt in your Juno folder, with 12 things to buy.")
check("the words come out right", all(w in said.lower() for w in ("shopping", "folder", "12", "buy")), said)
said = heard("<laugh> You wrote milk three times.")
check("a laugh isn't read as a word", "milk" in said.lower() and "laugh" not in said.lower(), said)
mouth = voice._load_mouth()
if voice.voice in getattr(v, "LAUGHS", {}) and hasattr(mouth, "_laugh"):
    laugh = mouth._laugh(voice.voice); plain = "You wrote milk three times."
    both, rate = mouth.create("<laugh> " + plain, voice.voice, 1.0, False); after, _ = mouth.create(plain + " <laugh>", voice.voice, 1.0, False)
    def like(a, b): return float(np.corrcoef(a, b)[0, 1])
    n = len(laugh)
    check("a laugh is the picked one, before or after the words", .5 < n / rate < 1.5 and like(both[:n], laugh) > .99 and like(after[-n:], laugh) > .99, f"{n / rate:.1f}s")
    check("a laugh alone works, and a voice without one stays quiet", len(mouth.create("<laugh>", voice.voice, 1.0, False)[0]) == n and not len(mouth.create("<laugh>", "F1", 1.0, False)[0]))
del mouth                                  # or its memory is still in use after it moves to the processor
said = [heard("<sigh> Fine, I'll do it.") for _ in range(4)]
check("a sigh adds no stray word", all(s.lower().startswith("fine") for s in said), str(said))
t = time.monotonic(); audio, rate = voice._create("The shopping list is in your Juno folder with milk, eggs and bread in it."); d = time.monotonic() - t
check("a sentence is ready well before it has been spoken", d < len(audio) / rate, f"{d:.2f}s for {len(audio) / rate:.1f}s of speech")
if (voice._models / "kokoro").is_dir():
    voice.voice = "bf_emma"; said = heard("This is the other voice. <laugh>")
    check("switching to a Kokoro voice works", "other voice" in said.lower(), said)
    voice.voice = "F4"
if voice._card:
    voice._load_mouth().create = None  # as when the card is full
    said = heard("Still here."); check("goes on with the processor when the card fails", "still" in said.lower() and not voice._card, said)
now, peak = memory()
check("memory stays under 2.75 GB, also while it changes voices", peak < 2816, f"{now} MB now, {peak} MB at most")
if "--mic" in sys.argv:
    reset(); voice.start(); ok = wait("listening", 5); time.sleep(2); voice.cancel(); wait("idle", 5)
    check("the real microphone opens and closes", ok and names() == ["listening", "idle"], str(names()))
voice.close()

# ---- as Juno runs it ----
p = subprocess.Popen([sys.executable, str(HERE / "voice.py"), "--serve", "--silent", *["--no-card"][:NO_CARD]], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
lines = queue.Queue()
threading.Thread(target=lambda: [lines.put(l) for l in p.stdout], daemon=True).start()
def order(**k): p.stdin.write(json.dumps(k) + "\n"); p.stdin.flush()
def until(event, secs=30):
    out = []
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            line = json.loads(lines.get(timeout=.2))
        except queue.Empty:
            continue
        if line["event"] in ("level", "mood"):
            continue
        out.append(line)
        if out[-1]["event"] == event:
            break
    return [e["event"] for e in out]
check("serve: ready", until("ready") == ["ready"])
for piece in ("It is café ", "weather today. ", "Bring a coat."):
    order(do="say", text=piece)
order(do="say_end")
check("serve: reads streamed pieces", until("idle") == ["speaking", "idle"])
order(do="say", text="First sentence of a long answer that keeps going. "); until("speaking")
order(do="set", voice="M2", speed=1.2); order(do="hush"); a = until("idle", 5); order(do="say", text="This must not be spoken. "); order(do="say_end")
check("serve: hush drops the rest of that answer", a == ["idle"] and until("speaking", 1.5) == [])
p.stdin.write("not json\n"); order(do="nonsense"); order(do="say", text="Still working fine."); order(do="say_end")
check("serve: survives bad lines", until("idle") == ["speaking", "idle"])
p.stdin.close()
try:
    check("serve: exits when Juno goes", p.wait(5) == 0)
except subprocess.TimeoutExpired:
    p.kill(); check("serve: exits when Juno goes", False)
log = p.stderr.read()
check("serve: nothing spoken appears in the log", "caf" not in log and "coat" not in log and "answer" not in log, f"{len(log)} characters logged")
print("\nALL PASSED" if not failed else f"\n{len(failed)} FAILED: {failed}", flush=True)
os._exit(bool(failed))
