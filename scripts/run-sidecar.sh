#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

source .venv/bin/activate
pip install -q -r sidecar/requirements.txt

if [ -z "${MODEL_PATH:-}" ]; then
  export MODEL_PATH="$ROOT/models/heretic/gemma-4-E4B-it-heretic-Q4_K_M.gguf"
fi

if [ ! -f "$MODEL_PATH" ]; then
  echo "Default model not found at: $MODEL_PATH"
  echo "Download it or set MODEL_PATH to your .gguf file."
  exit 1
fi

python3 sidecar/main.py
