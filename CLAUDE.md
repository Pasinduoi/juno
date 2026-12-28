# Juno

A Windows desktop app for a local AI model: chat, voice, and an agent that uses the PC. React + Tauri window (`src`, `src-tauri`), Python sidecar (`sidecar`), agent engine Pi, models run by llama-server or Strata. `README.md` explains how it works.

## Setting it up for someone new

The model and the agent engine are not in this repository. Go through the steps in order and check each one before the next. Tell the user the size before each big download, and ask before installing programs.

### 1. Look at the PC first

- Made and tested on Windows 10 with an RTX 3060 (12 GB) and 32 GB of memory. The default model needs an NVIDIA card with about 12 GB, about 15 GB of **free** memory and about 30 GB of disk (another 20 GB for the optional step 7).
- On a smaller PC, use a smaller GGUF model that llama-server can run. Everything else stays the same.
- The agent's app control, the installer and step 7 are Windows only. The rest has not been tested on a Mac.

### 2. Tools

| Tool | Get it from |
|---|---|
| Node.js 22.19 or newer | https://nodejs.org |
| Python 3.12 | https://www.python.org/downloads/ |
| Rust | https://rustup.rs |
| Visual Studio Build Tools, "Desktop development with C++" | https://visualstudio.microsoft.com/visual-cpp-build-tools/ |
| Unsloth Desktop (brings llama-server with GPU support) | https://unsloth.ai or `winget install --id UnslothAI.Unsloth --exact` |

Open Unsloth Desktop once and let its setup finish. Check: `~/.unsloth/llama.cpp/build/bin/Release/llama-server.exe` exists. Another llama-server that supports the model works too: set `LLAMA_SERVER_PATH` to it.

### 3. The model (about 20 GB)

https://huggingface.co/OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF

Juno uses the **UD-IQ4_XS** version: two model files and one `mmproj` file for reading pictures. Keep all three in one folder.

```powershell
py -3.12 -m pip install -U huggingface_hub
hf download OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF --include "Qwen4-35B-A3B-Uncensored-Heretic-v3-UD-IQ4_XS-*.gguf" "mmproj-Qwen4-35B-A3B-BF16.gguf" --local-dir "C:\Models\Qwen4-35B-A3B-Heretic-v3"
```

This is an uncensored model: it refuses very little. Tell the user before downloading. The original is https://huggingface.co/Qwen/Qwen4-35B-A3B.

### 4. The agent engine

Pi, https://pi.dev (npm package `@earendil-works/pi-coding-agent`). Use this version, because Juno's extension is written for it:

```powershell
npm install --prefix "$HOME\.juno\pi" --ignore-scripts @earendil-works/pi-coding-agent@1.11.0
```

Check: `~/.juno/pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js` exists. No account or key is needed; Pi talks to the local model.

### 5. Voice (optional, about 1.8 GB)

Without this, the Voice tab says that it isn't installed and Chat has no mic. From the project folder:

```powershell
py -3.12 -m venv "$HOME\.juno\voice\env"
& "$HOME\.juno\voice\env\Scripts\python.exe" -m pip install --no-deps -r voice\requirements.lock.txt
Copy-Item voice\voice.py, voice\test_voice.py "$HOME\.juno\voice"
hf download Systran/faster-whisper-base.en config.json model.bin tokenizer.json vocabulary.txt --local-dir "$HOME\.juno\voice\models\whisper"
hf download istupakov/parakeet-tdt-0.6b-v2-onnx config.json vocab.txt encoder-model.int8.onnx decoder_joint-model.int8.onnx --local-dir "$HOME\.juno\voice\models\parakeet"
hf download pipecat-ai/smart-turn-v3 smart-turn-v3.2-cpu.onnx --local-dir "$HOME\.juno\voice\models\turn"
hf download Supertone/supertonic-3 --include "onnx/*" "voice_styles/*" "LICENSE" --local-dir "$HOME\.juno\voice\models\supertonic"
```

`--no-deps` matters: the list is complete, and without it pip also installs the plain `onnxruntime`, which breaks the graphics card version. The voice, Supertonic 3, is under the OpenRAIL-M license, which has rules on use (for example, no impersonating people).

It hears with NVIDIA's Parakeet (CC-BY-4.0 license), and checks short answers it isn't sure of with Whisper. Both are needed: Parakeet alone hears a short "no" as "yeah".

Smart Turn (BSD-2-Clause, 9 MB) hears whether you have finished talking. Without it Juno waits a fixed time.

It speaks on the graphics card, using NVIDIA's files from Unsloth Desktop (`CUDA_FILES` in `voice/voice.py`). Without them it uses the processor, which is slower.

Check: `& "$HOME\.juno\voice\env\Scripts\python.exe" "$HOME\.juno\voice\test_voice.py"` ends with `ALL PASSED`, and says "voice loaded … on the graphics card". It makes no sound and doesn't open the mic.

### 6. Build and install Juno

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r sidecar\requirements-desktop.txt
npm ci
.venv\Scripts\python.exe scripts\build-sidecar.py
npx tauri build --bundles nsis
```

The installer is `src-tauri\target\release\bundle\nsis\Juno_1.0.0_x64-setup.exe`. Windows may warn that it isn't signed. In Juno, open **Settings**, choose the model file ending in `00001-of-00002.gguf`, and wait for **Ready**.

**Before the first agent task, tell the user this:** the agent starts with **Full access**. It runs commands, changes files and sends messages without asking, also from the Voice tab. Suggest **Ask first** until they trust it. The choice is in Settings, Agent. The rules are a filter, not a sandbox.

### 7. Strata, a faster engine (optional, about 25 GB more)

https://github.com/Niko1221/Strata (`strata-control-…-windows-x86_64.zip` under Releases). Juno works without it, only slower. Do this last, and leave it out if it gives trouble: this part was set up by hand on one PC, with version 0.1.95.

1. Unpack it to `~/.juno/strata/terminal/<version>` and make a junction `~/.juno/strata/terminal/current` to that folder. `current/strata.py` must exist.
2. Set `STRATA_DATA_DIR` to `~/.juno/strata/data` and `STRATA_COMPONENTS_DIR` to `~/.juno/strata/components`, for this window only. Close Juno.
3. See the plan and its sizes with `--plan`, then run it without: `current\bin\strata.cmd launch --family qwen4-35b-a3b --model UD-IQ4_XS --model-path "<the 00001-of-00002 file>" --custom-label Heretic-v3 --context 32k --vision off --drafting auto --tune skip --access local --port 8099 --yes --no-tui`. When it answers, stop it with `strata.cmd launch --stop`.
4. Copy the run settings it made (`launch\<name>.json` in Strata's state folder, `%LOCALAPPDATA%\Strata`) to `~/.juno/strata/models/`. Compare with `docs/strata-settings-example.json` and add what is missing: `juno_memory_copy_mib` and `vision`. `own_gguf_files.shard1` must be exactly the path chosen in Juno.
5. Start Juno. `http://localhost:8765/health` shows `"engine":"Strata"`. If it shows `llama.cpp`, look in `~/.juno/strata/logs/engine.log`.

## Working on the code

- Types: `npx tsc -b`. Tests: `.venv\Scripts\python.exe sidecar\test_agent_policy.py`, and the same for `test_memory.py`, `test_engine_plan.py`, `test_extras.py` (reminders, lights, hotkeys), `test_undo_pages.py` (Undo, web pages, reading files, dropped files, the chat's extras), `test_voice_api.py`, `test_voice_talk.py` and `test_remote.py` (the page for other devices, with break-in attempts).
- The page for other devices is `remote.html` and `src/remote`, built by `npm run build:remote` (the sidecar build does it too). Its locks are explained at the top of `sidecar/remote.py`; don't weaken them, and never use port 443, 8443 or 10000, which Tailscale Funnel can make public.
- Never change the identifier `com.terminal.desktop` or the `terminal_*` storage keys: saved chats are stored under them.
- Use the colour names in `src/theme.css` (`bg-paper`, `text-ink`), so light and dark mode both work.
- Only one engine fits on the card. End Juno before starting another copy of the model or installing: closing its window only hides it, so use Quit in the tray or `Juno.exe --quit`.
- `voice/voice.py` runs from its copy in `~/.juno/voice`, so copy it there after a change.
- What Juno remembers is in `~/.juno/memory`, outside this folder. Never copy it into the repository.
- Don't loosen the rules in `sidecar/agent_policy.py` unless the user asks for it.
