#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${WHISPERTYPE_PYTHON:-$(command -v python3.12 || true)}"

die() { echo "ERROR: $*" >&2; exit 1; }
[[ -n "$PYTHON" && -x "$PYTHON" ]] || die "Python 3.12 is required"
"$PYTHON" -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 12))' || die "Python 3.12 is required"

"$PYTHON" -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/python" -m pip install --disable-pip-version-check -r "$ROOT/requirements.lock"

WHISPERTYPE_PYTHON="$ROOT/.venv/bin/python" "$ROOT/Linux/test_setup.sh"
"$ROOT/install-launcher.sh"

echo
echo "Installation verified. Run: whispertype (or vc), or open WhisperType from Applications."
echo "Transcription is online only: use a saved Codex/ChatGPT sign-in or an approved OpenRouter key."
