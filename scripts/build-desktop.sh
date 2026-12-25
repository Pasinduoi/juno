#!/usr/bin/env bash
# Juno — macOS desktop build (run on a Mac; cannot cross-compile from Windows).
set -euo pipefail
cd "$(dirname "$0")/.."

echo ""
echo " Juno — macOS desktop build"
echo " =============================="
echo ""

command -v rustc >/dev/null || { echo "ERROR: Install Rust from https://rustup.rs"; exit 1; }
command -v node >/dev/null || { echo "ERROR: Install Node.js."; exit 1; }

if [[ ! -f .venv/bin/python ]]; then
  echo "ERROR: .venv not found. Example setup:"
  echo "  python3 -m venv .venv && source .venv/bin/activate"
  echo "  pip install -r sidecar/requirements.txt"
  exit 1
fi

# shellcheck source=/dev/null
source .venv/bin/activate

echo "[1/3] Building inference sidecar..."
python scripts/build-sidecar.py

echo ""
echo "[2/3] Building web UI..."
npm run build

echo ""
echo "[3/3] Building Tauri app (.app + .dmg)..."
npm run tauri:build

echo ""
echo " Done. Bundles:"
echo "   src-tauri/target/release/bundle/macos/"
ls -la src-tauri/target/release/bundle/macos/ 2>/dev/null || true
echo ""
echo " First launch (unsigned): right-click Juno.app → Open, or:"
echo "   xattr -dr com.apple.quarantine /Applications/Juno.app"
echo ""
