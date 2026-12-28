# Juno

A Windows desktop app for an AI that runs on your own PC: chat, voice, and an agent that does tasks while you're away.

Built with **Tauri** (window) + **React** (interface) + **llama.cpp** or **[Strata](https://github.com/Niko1221/Strata)** (local models) + **[Pi](https://pi.dev)** (agent engine).

## Set it up

Open this folder in Claude Code and say: **"Set up Juno for me."** The steps are in [CLAUDE.md](CLAUDE.md), and you can follow them by hand too. The big parts are not in this repository:

| Part | Where |
|---|---|
| Model (about 20 GB) | [Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF](https://huggingface.co/OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF), version UD-IQ4_XS |
| Agent engine | [Pi](https://pi.dev), version 1.11.0 |
| Voice (optional) | [Parakeet 0.6B v2](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v2-onnx), [faster-whisper-base.en](https://huggingface.co/Systran/faster-whisper-base.en) and [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) |
| Faster engine (optional) | [Strata](https://github.com/Niko1221/Strata/releases) |

It was made on a PC with an RTX 3060 (12 GB) and 32 GB of memory. The model is uncensored, and the agent starts with full access to the PC without asking, so pick **Ask first** in Settings, Agent, until you trust it.

## The agent

- Install its engine once (needs Node.js 22.19 or newer): `npm install --prefix ~/.juno/pi --ignore-scripts @earendil-works/pi-coding-agent@1.11.0`
- **Ask first** checks every change with you, **Folder access** edits files in its folders by itself, **Full access** (default) does everything by itself, including sending messages, and only asks before buying or paying in an app.
- It can use other apps: read their windows, click and type (`sidecar/agent_desktop.py`). Juno, Claude, terminals and password managers are off limits. The PC must be unlocked.
- Tasks and schedules run while Juno is open and the PC is awake.
- Data is in `~/.juno/agent`. Originals of changed files are kept in `originals`.
- It thinks before each step, up to 6,000 tokens (`_write_pi_config` in `sidecar/agent.py`), and up to 700 before a routine step in an app or folder that follows one that worked (`SHORT` in `sidecar/agent_extension.ts`).
- What keeps it quick: after a click it gets only what changed in the window; after a mistake it gets the window as it is now; it presses buttons without your mouse, so you can keep working; and it starts reading its instructions while you type the task. When several pages of a site don't have what it looks for, it stops and says so.
- It thinks twice before it presses Like, Dislike, Subscribe or Follow for you, and does it only if you asked for that (`reacts` in `sidecar/agent_desktop.py`).
- With Full access it can look and read in AppData, but not change it, and not where passwords, cookies and sign-ins are kept (by name, `_holds_sign_ins` in `sidecar/agent_policy.py`).
- It stops by itself when it keeps repeating a step that gives the same result.
- The permission rules are a filter, not a sandbox. A command that runs has your full access to the PC.

Code: `sidecar/agent*.py`, `sidecar/agent_extension.ts`, `src/components/agent`. Tests: `python sidecar/test_agent_policy.py`.

### Undo

A finished task lists the files it wrote, moved or put in the Recycle Bin, with **Undo changes**. Files that changed again afterwards are left alone unless you insist, and what Undo replaces is copied too. When you delete a task you can still undo it for 30 days, in Settings, Agent. What commands and apps changed can't be undone. Code: `sidecar/undo.py`.

Click a file in that list to open it, or the folder beside it to see where it is. Programs and scripts are never run from there: code opens in Notepad, and anything else is only shown in its folder.

### Dropping files on a task

Drop files or folders on the Agent page and say what to do with them ("sort these", "summarise this"). A folder becomes one that the task may work in. With up to five files, their text goes along with the task. Files that may hold keys or passwords are refused. Code: `sidecar/agent_files.py`.

### Long pages

The agent reads web pages and PDFs on the web in parts of 10,000 characters, or asks for the places with certain words. Code: `sidecar/webpages.py`. Tests for this, Undo and the chat: `sidecar/test_undo_pages.py`.

## Chat

- It knows the facts in Juno's memory. Say "remember that…" or "forget that…" and it saves or drops one, with an Undo.
- Drop files anywhere on the page, paste them, or use the paperclip: up to 8 pictures and files in one message. It reads PDF, Word (.docx), Excel (.xlsx), and text or code of any kind (`sidecar/documents.py`). Of a PDF it also sees pictures of its pages, up to 4 at a time, so it can use charts and scans (`sidecar/pdf_pictures.py`). Windows draws them. Ask about a page by its number to have it look at that one. Short files are read whole; of long ones it gets the beginning and the pieces that fit your question. The text and the pictures of the pages stay in `~/.juno/chat-files` until you delete the chat. Pictures you add yourself are only kept until Juno closes. Of a scanned PDF without text it can see the first 12 pages. Old .doc and .xls files don't work.
- Select words in an answer and press **Quote** to ask about just those. It works in the agent's tasks too. Quoted words are not treated as yours: they never save a memory or open an address.
- Copy an answer, your own message or a block of code with the small buttons that show when you point at it. The faint arrow under the last answer asks again. The pencil under your message changes it and asks again from there; what came after it goes.
- Rename a chat with the pencil in the list. A deleted chat can come back for 10 seconds.
- Ctrl+N starts a new chat, Ctrl+F searches your chats, Esc stops an answer.
- With web search on (the globe), it reads the best pages, and pages you link to.
- The chat list has a search box for all your old messages.

## Running in the background

While the agent uses an app, a soft glow with a faint grid of dots moves around the edge of that screen (`sidecar/screen_border.py`). The glow goes when the task ends or waits for you, clicks go through it, and it isn't in the pictures that Juno takes of the screen.

Closing the window keeps Juno in the tray, next to the clock, so schedules, reminders and the wake word go on. Right-click the icon and choose **Quit Juno** to end it and free the graphics card. Settings, Background, turns this off, and turns on starting with Windows. `Juno.exe --quit` ends it from a script, for example before an update.

## Memory

The agent remembers what you tell it to ("remember that I take oat milk", "when I say movie time, open Netflix"), and learns lasting preferences and steps that worked by itself. Say "forget that…" to drop something. In the Voice tab it also teases you about small habits that your own words showed, such as putting things off (never health, looks, money or relationships). Everything it knows is in text files, which **Settings, Memory** opens and where you can also stop it saving.

- It is all plain text on your PC, in `~/.juno/memory`: `cues.md` is a short list that the agent always gets, and `topics/` and `skills/` hold one small file for each line in it.
- `sidecar/memory.py` picks the files by the words in your message, without the model: two at most, and only a few lines in a spoken conversation, because every 100 tokens take the engine about a quarter of a second to read. The list sits in the fixed part of the instructions, which the engine reads once.
- `sidecar/memory_review.py` looks back at a finished task when Juno has been idle for two minutes, and stops as soon as you need it. The model only suggests; code decides. It sees your words and which steps were taken, never what a page, file or app said.
- Passwords, keys and card numbers are refused, and so is anything about permissions. These are filters, so have a look at the list now and then.
- In Chat, `sidecar/chat_memory.py` first looks for a request in what you typed, without the model. Only then does a short extra step, about two seconds, decide what to keep, under the same rules. Chat saves only what you ask for; it doesn't learn by itself. When something is refused, code writes that sentence, not the model.
- Tests: `sidecar/test_memory.py`, and `sidecar/test_undo_pages.py` for the chat.

## Voice

**The Voice tab** is a spoken conversation with the agent, so it can use the PC. Press the mic once and talk; Juno does it, answers aloud and listens again. Saturn's rings show the sound: yours runs in to the planet in red, Juno's runs out from it. Press the mic to interrupt. "Juno, stop" ends everything: the voice, the task and the conversation. With the wake word or free flow on, that also works while Juno is busy and says nothing. End only ends the conversation. Juno also understands when you are done ("that's all, thanks", "never mind", "right, I'm off to bed"): it turns the mic off without another word. Work that is still going carries on, except after "never mind". The mic also goes off after a minute without a word.

- **Hotkeys** work from any app while Juno is open: Ctrl+Alt+J talks, Ctrl+Alt+K stops everything. Change them in Settings, Voice.
- **The wake word** (the switch "Say “Juno” to start" in Settings, Voice, off at first): say "Juno, what's the weather?" from any app, or only "Juno", and then what you want within 12 seconds. It chimes about a fifth of a second after its name, and the mic stays open through that. The mic is then always on while Juno is open. The sound is checked on this PC, and everything that isn't said to Juno is dropped. It also hears its name while a video plays or other people talk, and then uses about 15% of a 16-thread processor for as long as the talk goes on.
- **Free flow** (the switch in the Voice tab) keeps the mic open while Juno works and talks, so you can talk over it. It takes its own voice out of what the mic hears; headphones make that surest. With both switches off, the mic is open on your turn, and while Juno talks only to hear "Juno, stop"; anything else is dropped.
- **It hears whether you have finished.** A small model ([Smart Turn](https://github.com/pipecat-ai/smart-turn), on the processor) and the words themselves decide, so Juno answers a finished sentence about 0.4 seconds sooner and waits longer when you stop in the middle of one.
- **A small Juno** stays on top of other windows while you talk outside the Voice tab, so you always see that the mic is on.
- **Things to ask:** "look at my screen" (it sees every monitor, with password managers blacked out), "remind me in 20 minutes", or "dim the lamp" if you have a Philips Hue lamp with Bluetooth near the PC (no Bridge needed; the first time, close the Hue app and turn the lamp off and on at the wall).
- Juno says so when a task of over a minute ends, or needs your OK.

- It has the agent's permission level. Because words can be misheard, Juno reads back every message before it sends it, and every command that deletes for good, and only a clear spoken yes lets that step run (`spoken_question` in `sidecar/agent_policy.py`). It recognises them by name, so it's a safety net, not a guarantee. Anything else that needs your OK is answered on the screen.
- `sidecar/voice_talk.py` runs the turns. A conversation is one task in the Agent tab. It thinks less than other tasks (`effort` in `sidecar/agent.py`), to answer sooner.

**The mic in Chat** writes what you say into the message box, where it waits for Send. The answer is read aloud.

- Nothing leaves this PC because of the voice, and recordings are never saved.
- The voice, its speed and the hotkeys are in **Settings, Voice**.
- While you talk, `Manager.prepare` in `sidecar/agent.py` already starts the agent and lets the model read its instructions, so the first answer comes sooner.
- `voice/voice.py` does the work as its own program in `~/.juno/voice`: listening on the processor, speaking on the graphics card (about 0.5 GB), or on the processor when the card can't be used. `sidecar/voice_api.py` starts it on first use and closes it after 10 unused minutes; it needs about 1.6 to 2.3 GB of memory, and up to 2.7 GB while it changes voices. Waiting for the wake word takes about 0.75 GB.
- Setting it up: step 5 in [CLAUDE.md](CLAUDE.md). Tests: `voice/test_voice.py` (with the Python in `~/.juno/voice/env`), `sidecar/test_voice_talk.py` and `sidecar/test_voice_api.py`.

## Away from the PC

Settings, **Away** opens a page for your own phone and computers: press Talk or type, and Juno works on this PC. Saturn's rings show who is talking. It is off until you turn it on, and needs [Tailscale](https://tailscale.com/download) on both, signed in to the same account.

1. In Settings, Away, turn on **Reach Juno from my other devices**, and choose **Add a device**.
2. Scan the code with the phone and choose **Pair this device**. On an iPhone, Share, **Add to Home Screen** makes it an app.

What keeps others out:

- **Your network.** The page is only on your private Tailscale network, on port 8447, which Tailscale Funnel can't put on the internet. Only the account that owns this PC gets an answer. Anything else you share with Tailscale stays as it is.
- **Your device.** A device is paired with a code that Juno shows on this PC, once, for 3 minutes. After that each visit needs its Face ID, fingerprint or PIN, and again after 15 minutes away. No passwords or cookies.
- **Your say.** This PC's window shows who is connected. Settings lists the devices and what happened, and can lock or remove them. The agent can't change any of this.

**Live screen** is a second switch, off at first. It shows your screen on the device while Juno works on a task, about twice a second. It is only a picture: nothing can be clicked from there. Password managers and sign-in windows are black, and nothing is recorded.

Somebody who holds your unlocked phone and can pass its lock can give Juno orders, with the permission from Settings, Agent. The PC has to be on and awake.

`sidecar/remote.py` is the server and `src/remote` the page. `sidecar/test_remote.py` tries to break in.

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
