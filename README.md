# Juno

A Windows desktop app for an AI that runs on your own PC: chat, voice, and an agent that does tasks while you're away.

Built with **Tauri** (window) + **React** (interface) + **llama.cpp** or **[Strata](https://github.com/Niko1221/Strata)** (local models) + **[Pi](https://pi.dev)** (agent engine).

## Set it up

Open this folder in Claude Code and say: **"Set up Juno for me."** The steps are in [CLAUDE.md](CLAUDE.md), and you can follow them by hand too. The big parts are not in this repository:

| Part | Where |
|---|---|
| Model (about 20 GB) | [Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF](https://huggingface.co/OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF), version UD-IQ4_XS |
| Agent engine | [Pi](https://pi.dev), version 1.11.0 |
| Voice (optional) | [faster-whisper-base.en](https://huggingface.co/Systran/faster-whisper-base.en) and [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) |
| Faster engine (optional) | [Strata](https://github.com/Niko1221/Strata/releases) |

It was made on a PC with an RTX 3060 (12 GB) and 32 GB of memory. The model is uncensored, and the agent starts with full access to the PC without asking, so pick **Ask first** in Settings, Agent, until you trust it.

## The agent

- Install its engine once (needs Node.js 22.19 or newer): `npm install --prefix ~/.juno/pi --ignore-scripts @earendil-works/pi-coding-agent@1.11.0`
- **Ask first** checks every change with you, **Folder access** edits files in its folders by itself, **Full access** (default) does everything by itself, including sending messages, and only asks before buying or paying in an app.
- It can use other apps: read their windows, click and type (`sidecar/agent_desktop.py`). Juno, Claude, terminals and password managers are off limits. The PC must be unlocked.
- Tasks and schedules run while Juno is open and the PC is awake.
- Data is in `~/.juno/agent`. Originals of changed files are kept in `originals`.
- It thinks before each step, up to 6,000 tokens (`_write_pi_config` in `sidecar/agent.py`).
- With Full access it can look and read in AppData, but not change it, and not where passwords, cookies and sign-ins are kept (by name, `_holds_sign_ins` in `sidecar/agent_policy.py`).
- It stops by itself when it keeps repeating a step that gives the same result.
- The permission rules are a filter, not a sandbox. A command that runs has your full access to the PC.

Code: `sidecar/agent*.py`, `sidecar/agent_extension.ts`, `src/components/agent`. Tests: `python sidecar/test_agent_policy.py`.

## Voice

**The Voice tab** is a spoken conversation with the agent, so it can use the PC. Press the mic once and talk; Juno does it, answers aloud and listens again. Press the mic to interrupt, say "goodbye" or press End to stop. The mic also goes off after a minute without a word.

- **Hotkeys** work from any app while Juno is open: Ctrl+Alt+J talks, Ctrl+Alt+K stops everything. Change them in Settings, Voice.
- **Free flow** (the switch in the Voice tab) keeps the mic open while Juno works and talks, so you can talk over it. It takes its own voice out of what the mic hears; headphones make that surest. With the switch off, the mic is only open on your turn.
- **A small Juno** stays on top of other windows while you talk outside the Voice tab, so you always see that the mic is on.
- **Things to ask:** "look at my screen", "remind me in 20 minutes", or the lights at home if you have a Philips Hue Bridge (the first time, press its round button).
- Juno says so when a task of over a minute ends, or needs your OK.

- It has the agent's permission level. Because words can be misheard, Juno reads back every message before it sends it, and every command that deletes for good, and only a clear spoken yes lets that step run (`spoken_question` in `sidecar/agent_policy.py`). It recognises them by name, so it's a safety net, not a guarantee. Anything else that needs your OK is answered on the screen.
- `sidecar/voice_talk.py` runs the turns. A conversation is one task in the Agent tab. It thinks less than other tasks (`effort` in `sidecar/agent.py`), to answer sooner.

**The mic in Chat** writes what you say into the message box, where it waits for Send. The answer is read aloud.

- Nothing leaves this PC because of the voice, and recordings are never saved.
- The voice, its speed and the hotkeys are in **Settings, Voice**.
- While you talk, `Manager.prepare` in `sidecar/agent.py` already starts the agent and lets the model read its instructions, so the first answer comes sooner.
- `voice/voice.py` does the work as its own program in `~/.juno/voice`: listening on the processor, speaking on the graphics card (about 0.5 GB), or on the processor when the card can't be used. `sidecar/voice_api.py` starts it on first use and closes it after 10 unused minutes; it needs up to about 1.8 GB of memory.
- Setting it up: step 5 in [CLAUDE.md](CLAUDE.md). Tests: `voice/test_voice.py` (with the Python in `~/.juno/voice/env`), `sidecar/test_voice_talk.py` and `sidecar/test_voice_api.py`.

## Dark mode

Settings, Look: match Windows, light or dark. The colours are in `src/theme.css`; use their names (`bg-paper`, `text-ink`) and both modes work. `scripts/make-paper.py night` draws the dark paper.

## The model's engine

Juno starts the fastest engine that works for the chosen model, and falls back to the next one:

1. **[Strata](https://github.com/Niko1221/Strata)**, for models with a settings file in `~/.juno/strata/models` (`sidecar/strata_server.py`). It needs its own prepared copy of the model (about 20 GB for Qwen4-35B-A3B, in `~/.juno/strata/data`).
2. **llama-server** with as many layers on the card as it takes for the rest to fit in free memory (`sidecar/engine_plan.py`).
3. **llama-server** with its own defaults, when too little memory is free. Much slower.

- While Strata starts, Windows enlarges its page file by up to 10 GB for about half a minute (`_hold_page_file`). Juno skips this, and Strata gets slower, when the disk is nearly full.
- Both fast ways need about 15 GB of free memory when Juno starts. Close big apps and restart Juno if answers are slow.
- To prepare another model: `strata launch --family … --model … --model-path …` once, then copy its run settings to `~/.juno/strata/models/<name>.json`, move its files under `~/.juno/strata/data`, and add `juno_memory_copy_mib` and `vision` like in the existing file.
- Thinking is limited to 20,000 tokens, or less in a long chat (`_think_then_answer` in `sidecar/engine.py`). When it runs out, Juno answers only what it finished and says so.
- Logs: `%LOCALAPPDATA%/com.terminal.desktop/llama-server.log` and `~/.juno/strata/logs/engine.log`. Tests: `python sidecar/test_engine_plan.py`.

The app identifier `com.terminal.desktop` and the `terminal_*` storage keys keep the app's old name on purpose: saved chats are stored under them.

## Files

```
src/           the interface (React)
src-tauri/     the window, and what starts the sidecar
sidecar/       models, chat, agent and its rules (Python)
voice/         speech to text and reading aloud, its own program
scripts/       building the sidecar and drawing the artwork
```

`Launch Juno.bat` runs it from the source in a browser, for chat only. Put your model's path in `scripts/model-path.local.bat` first.
