"""Saving and forgetting from the chat.

The chat only writes answers, so this happens just before one. Plain code first looks for a request
in what the user typed; without one, nothing here runs and nothing takes longer. The model then says
what to keep. It sees the user's words and what is known, never a file or a page, and its suggestion
goes through the same checks as the agent's.
"""

from __future__ import annotations

import json
import re
import sys
import threading

import memory_review as review
from memory import Memory, Refused, check_said, own_sentence, told_directly

LONG = 600  # a longer message is mostly pasted text: only how it begins and ends can ask for something

# Taught for later. Shorter than the agent's list: a chat is full of "if I want to…".
_TEACHES = re.compile(r"\bwhen(ever)? i (say|type|write)\b|\bcall me\b", re.IGNORECASE)
_WONDERS = re.compile(r"\W*((and|but|so|ok|okay|juno|hey|also)\W+)*(how|what|why|where|who|which|do|does|did|is|are|was|were|should)\b", re.IGNORECASE)

_ASK = """You keep the small memory of Juno, an assistant on the user's PC. The user wrote the last message below in a chat. Does it ask Juno to remember, note, save or forget something, or tell a lasting fact for Juno to know? Then say what exactly.

Already known, by topic. To add to one of these or change it, use exactly the same "about": {known}

Answer with JSON only:
{"remember": [{"text": "one short sentence in the user's own words, starting with 'The user' or 'Their'", "about": "topic in 1 to 4 words", "words": ["2 to 6 words that would come up when this matters"], "always": false, "replaces": ""}], "forget": ""}
One entry for each fact, with the user's own word for things: "veggie" stays "veggie". When they only say "save that", keep what Juno had just said, as a plain fact, such as "The crow mascot's name is Corvus", not that they asked for it or like it. "always" is only for a fact that matters in nearly every chat, such as their name or how they want answers. "replaces" is the old fact when they correct one. "forget" is only for when they ask to forget something: the line from the list of what is remembered, copied exactly. If that line also says something they didn't ask to forget, put the rest of it in "remember".
If they only ask a question, talk about saving a file or writing a text, or use the word "remember" about the past: {"remember": [], "forget": ""}"""


# Clearly a request, so when nothing came of it the user has to know.
_PLAINLY = re.compile(r"\W*((please|can|could|would|will|you|juno|hey|ok|okay|and|now|also)\W+)*(?:(forget|delete|remove|unlearn)|(remember|memori[sz]e|save|note))\b", re.IGNORECASE)


def _spoken(text: str) -> str:
    """What the user most likely typed themselves."""
    parts = [p.strip() for p in text.split("\n") if p.strip()]
    if len(text) <= LONG or not parts:
        return text
    ends = list(dict.fromkeys((parts[0], parts[-1])))
    return "\n".join(p for p in ends if len(p) <= 300)


def asks(text: str, before: str = "") -> bool:
    """Whether this may be a request to keep or drop something. `before` is Juno's last answer."""
    if re.fullmatch(r"\W*((never ?mind|ok|okay|oh|just|no)\W+)*forget (about )?it\W*", text, re.IGNORECASE):
        return False
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if (review.ASKS.search(sentence) or review.DROPS.search(sentence) or _TEACHES.search(sentence)) and not _WONDERS.match(sentence):
            return True
    return bool(len(text) < 60 and review._AGREES.match(text) and re.search(r"\b(remember|memory)\b[^?]*\?", before, re.IGNORECASE))


def _own(messages: list[dict], questions: list[str]) -> list[str]:
    """Juno's last answers, which the user may ask to keep. None if anything in this chat could hold
    someone else's words: a file, a picture, or an answer that used the web or isn't known not to."""
    for m in messages[:-1] if messages[-1]["role"] == "user" else messages:
        if m["role"] == "assistant" and not m.get("plain"):
            return []
    if any(m.get("files") or isinstance(m.get("content"), list) for m in messages):
        return []
    return [q for m, q in zip(messages, questions) if m["role"] == "assistant"][-3:]


def request(messages: list[dict], questions: list[str]) -> dict | None:
    """What the newest message asks, if it may ask for anything. Before files get into the messages."""
    now = _spoken(questions[-1])
    juno = next((q for m, q in reversed(list(zip(messages, questions))) if m["role"] == "assistant"), "")
    if not asks(now, juno):
        return None
    said = [_spoken(q) for m, q in zip(messages, questions) if m["role"] == "user"][-4:]
    own = _own(messages, questions)
    quote = messages[-1].get("quote") or ""
    return {"now": now, "said": said, "own": ([quote] if quote and own else own), "quote": quote if own else ""}


def _prompt(asked: dict, memory: Memory) -> list[dict]:
    always, cues = memory.load()
    known = "; ".join([*always, *(c.about for c in cues if c.kind == "topics")]) or "nothing yet"
    lines = _lines(memory) if review.DROPS.search(asked["now"]) else []
    text = "What is remembered:\n" + "".join(f"- {x}\n" for x in lines)[:3000] + "\n" if lines else ""
    text += "".join(f"Earlier, the user: {s}\n" for s in asked["said"][:-1])
    text += "".join(f"Earlier, Juno: {a[-600:]}\n" for a in asked["own"][-1:] if not asked["quote"])
    text += f"The user points at these words of Juno: {asked['quote'][:600]}\n" if asked["quote"] else ""
    return [{"role": "system", "content": _ASK.replace("{known}", known)}, {"role": "user", "content": f"{text}Last message, the user: {asked['now']}"}]


def _lines(memory: Memory) -> list[str]:
    always, cues = memory.load()
    return [*always, *memory.habits(), *(x.lstrip("-* ").strip() for c in cues if c.kind == "topics" for x in memory.body(c).split("\n") if x.strip())]


def _keep(fact: dict, asked: dict, memory: Memory, dropped: str = "") -> str:
    """`dropped` is a line that was just forgotten: what else it said may stay."""
    text, said = str(fact.get("text") or ""), asked["said"]
    try:
        check_said(text, [*said, *asked["own"], dropped])
    except Refused:
        text = own_sentence(text, said[-3:]) or told_directly(said[-1])
        if not text:
            raise
    return memory.remember(text, str(fact.get("about") or ""), fact.get("words") or (), always=fact.get("always") is True, replaces=str(fact.get("replaces") or ""))


def apply(answer: str, asked: dict, memory: Memory, saving: bool) -> list[str]:
    """Does what the model made of it, as far as the rules allow. Returns what happened."""
    try:
        found = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])
    except ValueError:
        return []
    if not isinstance(found, dict):
        return []
    done: list[str] = []
    facts, drop, dropped = found.get("remember"), found.get("forget"), ""
    if isinstance(drop, str) and drop.strip() and review.DROPS.search(asked["now"]):
        try:
            before = _lines(memory)
            done.append(memory.forget(drop.lstrip("-* ")))
            dropped = " \n ".join(x for x in before if x not in _lines(memory))
        except Refused as exc:
            done.append(str(exc))
    for fact in (facts if isinstance(facts, list) else [])[:3]:
        if not isinstance(fact, dict) or not fact.get("text"):
            continue
        if not saving:
            return [*done, "Not saved: the user turned saving off, in Settings, Memory."]
        try:
            done.append(_keep(fact, asked, memory, dropped))
        except Refused as exc:
            done.append(str(exc))
        except (TypeError, AttributeError):
            continue
    return list(dict.fromkeys(done))


# What the user reads when something was refused. The model doesn't word this: it once said "Got it".
_WHY = {
    "passwords": "Passwords, keys, sign-ins and card or account numbers are never kept in memory.",
    "what Juno may do": "A memory can't change what I may do, or make me skip a question. You set that in Settings, Agent.",
    "turned saving off": "Saving is turned off in Settings, Memory.",
    "only what the user said": "I only keep what you tell me yourself. Say it in your own words and I'll save it.",
    "no memory fits": "No memory fits that. Settings, Memory opens them all.",
    "is full": "My memory is full, so something has to be forgotten first.",
    "too long": "There is already too much saved about this. Settings, Memory opens the files, where you can shorten it.",
}


def _refusal(done: list[str]) -> str:
    parts = []
    for text in done:
        why = next((w for key, w in _WHY.items() if key in text), "Something went wrong.")
        parts.append(f"I didn't {'delete anything' if text.startswith('Nothing was') else 'save that'}. {why}")
    return " ".join(dict.fromkeys(parts))


def run(asked: dict, llm, memory: Memory, saving: bool, stop: threading.Event) -> tuple[str, str, bool]:
    """Saves or forgets. Returns a note for the model, so that it says what really happened, words to
    show before the answer, and whether those are the whole answer."""
    try:
        answer = review.ask_model(llm, _prompt(asked, memory), stop)
        done = [] if stop.is_set() else apply(answer, asked, memory, saving)
        plainly = _PLAINLY.match(asked["now"])
        if not done and plainly and len(asked["now"]) <= 160:
            done = ["Nothing was deleted: no memory fits that." if plainly[3] else "Not saved: only what the user said themselves."]
    except Exception as exc:  # noqa: BLE001 - the user still gets an answer
        print(f"Memory not changed: {type(exc).__name__}", file=sys.stderr)
        done = ["Not saved: something went wrong."]
    if not done:
        return "[Memory: nothing was saved or deleted for this message.]\n\n", "", False
    refused = [d for d in done if d.startswith(("Not saved", "Nothing was"))]
    went = " ".join(d.rstrip(".") + "." for d in done if d not in refused)
    say = _refusal(refused) if refused else ""
    note = f"Done just now: {went} Confirm that in a few words." if went else "Nothing was saved or deleted."
    if say:
        note += f" The user has just read this: “{say}” Don't repeat it and don't say otherwise. Go on with the rest of their message."
    return f"[Memory. {note}]\n\n", say, bool(say and not went and len(asked["now"]) <= 160)
