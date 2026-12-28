"""Looks back at a finished task, while Juno is idle, for something worth remembering.

The model only suggests. It sees the user's own words and which steps were taken, never what a
page, file or app said, and its suggestions go through the checks in memory.py and here.
Most tasks are never looked at: plain code first decides whether there could be anything.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable

from memory import FILE_LIMIT, Memory, Refused, _run_of, check_said, words_in

# What the user says when something should be kept, or dropped, straight away.
# Many ways to ask, because a real request that isn't recognised is refused.
ASKS = re.compile(r"\b(remember|(don'?t|do not|never)( ever)? forget|memori[sz]e|remind yourself|(keep|bear) in mind|for (the )?future|from now on|in future"
                  r"|learn (this|that|how)|(sav(e|ing)|keep|store|log) (this|that|it|my|our|the steps|the fact|how)"
                  r"|(to|in|into|as|a|your|the) memor(y|ies)|(take|make|add|leave|keep) (a |another )?(quick )?note|(to|in|into) (your|the|my) notes|note (that|this|it|down)"
                  r"|(write|jot|note|get|put) (this|that|it|these) down|(write|jot) down|(just )?so (that )?you know|for (your )?(reference|info|information)|fyi"
                  r"|you should know|(i )?want you to know)\b", re.IGNORECASE)
# "When I say it's movie time, open Netflix": taught for later, without the word remember.
_TAUGHT = re.compile(r"\b(when(ever)?|if|(every|each|any) ?time|once|as soon as) i('?m)? (say|ask|tell|type|mention|call|want|need|get|start|come|go|open)\b|\bi (mean|meant)\b|\b(that|it|this)('?s| is) (called|short for)\b", re.IGNORECASE)
_AGREES = re.compile(r"\W*(yes|yeah|yep|yup|sure|ok|okay|please|go on|go ahead|do it|do that|try again)\b", re.IGNORECASE)
_OFFER = re.compile(r"\b(remember|memory|save|keep|note)\b", re.IGNORECASE)
DROPS = re.compile(r"\b(forget|unlearn|don'?t remember|do not remember|stop remembering|(delete|remove|clear|wipe|drop)\b.{0,40}\b(memor\w+|remember\w*|skill|note))\b", re.IGNORECASE)
_LASTING = re.compile(r"\bi('?m| am| like| love| hate| prefer| always| never| usually| live| work| use| want you| don'?t (like|want|eat|drink|use))\b|\bmy [\w'’]+( [\w'’]+){0,3} (is|are|was|goes|lives|works|likes|has)\b"
                      r"|\bcall me\b|\b(always|never|instead of|rather than|every time|whenever|by default|next time|the way i)\b|\bi'?d rather\b", re.IGNORECASE)
_UNHAPPY = re.compile(r"\b(wrong|not what|didn'?t work|doesn'?t work|not working|undo|that'?s not|incorrect|you (missed|forgot|broke|didn'?t)|failed|try again|stop)\b", re.IGNORECASE)
# Where a habit may show, for Juno to tease with.
_HABIT = re.compile(r"\b(later|tomorrow|next week|still have(n'?t| not)|have(n'?t| not) (even )?(started|finished|done|got)|forgot|forget|again|keep|kept|(get|got|getting) (a)?round to|put(ting)? (it |this |that )?off"
                    r"|procrastinat\w*|lost|can'?t find|too many|another one|one more|last.minute|gave up|given up|oops|my bad|lazy|can'?t be bothered|should (really|probably)|meant to|supposed to)\b", re.IGNORECASE)
# Reading these can put someone else's words in the model's head.
WEB = {"web_search", "web_fetch"}
LEAST_STEPS = 3
_SAID_ROOM, _STEPS_ROOM = 1800, 1400

_ASK = """You keep a small memory for Juno, an assistant on the user's PC. Below is what the user said in one finished task{steps_too}. Decide what is worth keeping for months.

A fact is worth keeping only if the user said it themselves and it will matter in other tasks: a lasting preference, something they like, hate or avoid, how they want things done, or a fact about them. Give each fact its own entry. Not worth keeping: what this one task was about, one-off choices, questions, guesses, moods, news, what was in a message to someone, anything about passwords or permissions. Usually nothing is worth keeping.{skill}

Juno also teases the user like a good friend. If their words show a small, harmless flaw or funny habit of their own, such as putting things off or losing files, add it as "habit", with the exact words that show it as "quote". It has to be what they do, not what they like, and not about health, looks, money, relationships, beliefs or anything that could hurt. Usually there is none: null.
Already noticed: {habits}

Already known, so don't repeat it. To add to one of these, use exactly the same "about":
{known}

Answer with JSON only:
{{"facts": [{{"text": "one short sentence in the user's own words, starting with 'The user' or 'Their'", "about": "topic in 1 to 4 words", "words": ["2 to 6 words that would come up when this matters"], "always": false}}], "skill": null, "habit": {{"text": "a few words, such as: puts off tidying the desktop", "quote": "the user's exact words"}}}}
"always" is only for a fact that matters in nearly every task, such as the user's name or language. With nothing to keep: {{"facts": [], "skill": null, "habit": null}}"""
_SKILL = """

The task also worked. If the steps would help to do the same kind of task again, add a skill: {"about": "when to use it, such as: send a Discord message", "words": ["2 to 4 cues, each one or two words the user would say, such as: discord message"], "text": "numbered short steps that worked, in general terms, without this task's names, message texts or dates"}. Leave out detours. For something anyone would do in one obvious step, use null."""


def said_in(data: dict, since: int = 0) -> list[str]:
    """Everything the user typed or said in this task."""
    first = [data.get("task", "")] if not since else []
    return first + [s["text"] for s in data.get("steps", [])[since:] if s["kind"] == "user"]


def _tools(data: dict, since: int = 0) -> list[dict]:
    return [s for s in data.get("steps", [])[since:] if s["kind"] == "tool" and s.get("tool") != "memory"]


def _typed(data: dict) -> str:
    return " \n ".join(s["did"]["text"] for s in data.get("steps", []) if s["kind"] == "tool" and (s.get("did") or {}).get("text"))


def worked(data: dict, since: int = 0) -> bool:
    """Only when nothing went wrong, and the user didn't complain."""
    steps = _tools(data, since)
    return (data.get("status") == "done" and not data.get("error") and len(steps) >= LEAST_STEPS
            and all(s.get("status") == "done" for s in steps) and not any(s["tool"] in WEB for s in _tools(data))
            and not any(_UNHAPPY.search(t) for t in said_in(data, 1)))


def may_keep(data: dict) -> bool:
    """Whether the user lately said something that is meant to last, or agreed when Juno offered to keep it.
    What is kept is checked apart from this: it has to be in the user's own words."""
    said = said_in(data)
    if any(p.search(t) for t in said[-3:] for p in (ASKS, _TAUGHT, _LASTING)):
        return True
    texts = [s.get("text", "") for s in data.get("steps", []) if s.get("kind") == "text"]
    return bool(_AGREES.match(said[-1]) and any(_OFFER.search(t) for t in texts[-3:]))


def confirmed_in(data: dict) -> list[str]:
    """Juno's last answers, when the user now asks to keep that. Only if it read and used nothing in
    this task: otherwise words from a page, a file or an app could be in them."""
    if _tools(data) or data.get("files"):
        return []
    now = said_in(data)[-1]
    if not (ASKS.search(now) or _AGREES.match(now)):
        return []
    return [s.get("text", "") for s in data.get("steps", []) if s.get("kind") == "text"][-3:]


def worth_a_look(data: dict) -> bool:
    since = data.get("reviewed", 0)
    if data.get("schedule") or data.get("status") != "done":
        return False
    return bool(data.get("learn")) or any(_LASTING.search(t) or ASKS.search(t) or _TAUGHT.search(t) or _HABIT.search(t) for t in said_in(data, since)) or worked(data, since)


def check_skill(text: str, data: dict) -> None:
    """The steps may not be copied from something it read, or hold what was typed for someone."""
    outputs = " \n ".join(s.get("output", "") for s in _tools(data))
    said = " ".join(said_in(data)).lower()
    if _run_of(text, outputs, 5):
        raise Refused("Not saved: those words come from a page, file or app, not from the user or from your own steps.")
    if _run_of(text, _typed(data), 3):
        raise Refused("Not saved: leave out what was typed or sent.")
    if any(u.lower() not in said for u in re.findall(r"(?:https?://|www\.)\S+", text)):
        raise Refused("Not saved: leave out links that the user didn't give.")


def check_fact(text: str, data: dict) -> None:
    check_said(text, said_in(data))
    if _run_of(text, _typed(data), 4):
        raise Refused("Not saved: that was part of a message.")


def did(tool: str, args: dict) -> dict:
    """The agent's own choices in a step, for a skill. Never what a window or page showed."""
    keep = {k: str(args[k])[:200] for k in ("command", "path", "from", "to", "name", "window", "keys", "direction", "scene") if args.get(k)}
    if tool == "fill_form" and isinstance(args.get("boxes"), list):
        return {"text": "\n".join(str(b.get("text", "")) for b in args["boxes"] if isinstance(b, dict))[:2000]}
    return keep | ({"text": str(args["text"])[:2000]} if tool == "type_text" and args.get("text") else {})


def _steps(data: dict, since: int) -> str:
    lines = []
    for n, step in enumerate(_tools(data, since), 1):
        args = {k: v for k, v in (step.get("did") or {}).items() if k != "text"}
        lines.append(f"{n}. {step['tool']} {', '.join(f'{k}: {v}' for k, v in args.items())}".strip())
    return "\n".join(lines)[:_STEPS_ROOM]


def question(data: dict, memory: Memory) -> list[dict]:
    since = data.get("reviewed", 0)
    skill = worked(data, since)
    always, cues = memory.load()
    known = "\n".join([f"- {a}" for a in always] + [f"- about: {c.about}" for c in cues]) or "- nothing yet"
    said = "\n".join(f"- {t}" for t in said_in(data, since))[-_SAID_ROOM:]
    text = f"What the user said:\n{said}" + (f"\n\nThe steps that were taken, in order:\n{_steps(data, since)}" if skill else "")
    # Without format(), which would trip over the braces in the skill's example.
    ask = _ASK.replace("{steps_too}", " and the steps that were taken" if skill else "").replace("{skill}", _SKILL if skill else "").replace("{known}", known).replace("{habits}", "; ".join(memory.habits()) or "nothing yet")
    return [{"role": "system", "content": ask.replace("{{", "{").replace("}}", "}")}, {"role": "user", "content": text}]


def keep(answer: str, data: dict, memory: Memory) -> list[str]:
    """Checks each suggestion and saves the good ones. Returns what was saved."""
    try:
        found = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])
    except ValueError:
        return []
    saved = []
    facts = found.get("facts") if isinstance(found, dict) else None
    for fact in (facts if isinstance(facts, list) else [])[:3]:
        try:
            text = str(fact["text"])
            check_fact(text, data)
            saved.append(memory.remember(text, str(fact.get("about") or ""), fact.get("words") or (), always=fact.get("always") is True))
        except (Refused, KeyError, TypeError, AttributeError):
            continue
    skill = found.get("skill") if isinstance(found, dict) else None
    if isinstance(skill, dict) and worked(data, data.get("reviewed", 0)):
        try:
            text = skill.get("text")
            text = ("\n".join(map(str, text)) if isinstance(text, list) else str(text or ""))[:FILE_LIMIT["skills"]]
            check_skill(f"{text}\n{skill.get('about')}", data)
            saved.append(memory.remember(text, str(skill.get("about") or ""), skill.get("words") or (), kind="skills"))
        except (Refused, TypeError, AttributeError):
            pass
    habit = found.get("habit") if isinstance(found, dict) else None
    if isinstance(habit, dict):
        try:
            text, quote = str(habit["text"]), " ".join(words_in(str(habit["quote"])))
            # Only with the user's own words to show for it, so that no joke is made up.
            if len(quote.split()) >= 3 and any(f" {quote} " in f" {' '.join(words_in(t))} " for t in said_in(data)) and not re.search(r"\d|https?:|@", text):
                saved.append(memory.notice(text))
        except (Refused, KeyError):
            pass
    return saved


def ask_model(llm, messages: list[dict], stop: threading.Event, opened: Callable = lambda stream: None) -> str:
    """The model's answer, or nothing when the user needs Juno."""
    answer = ""
    stream = llm.create_chat_completion(messages=messages, stream=True, max_tokens=500)
    try:
        for chunk in stream:
            if stop.is_set():
                return ""
            answer += (chunk["choices"][0].get("delta") or {}).get("content") or ""
    finally:
        stream.close()
    return answer
