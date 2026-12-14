#!/usr/bin/env bash
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_DIR="$(dirname "$SCRIPT_DIR")"
FAILURES=0

pass() { printf '   ✓ %s\n' "$1"; }
note() { printf '   - %s\n' "$1"; }
fail() { printf '   ✗ %s\n' "$1"; FAILURES=$((FAILURES + 1)); }

if [[ -n "${WHISPERTYPE_PYTHON:-}" ]]; then
    PYTHON="$WHISPERTYPE_PYTHON"
elif [[ -x "$BASE_DIR/.venv/bin/python" ]]; then
    PYTHON="$BASE_DIR/.venv/bin/python"
elif command -v python3.12 >/dev/null 2>&1; then
    PYTHON="$(command -v python3.12)"
else
    PYTHON="$(command -v python3 2>/dev/null || true)"
fi

echo "=== WhisperType online setup check ==="
echo
echo "1. Runtime Python:"
if [[ -n "$PYTHON" && -x "$PYTHON" ]]; then
    "$PYTHON" --version
    pass "$PYTHON"
else
    fail "Python 3.12 was not found"
fi

echo
echo "2. Python dependencies (using the runtime above):"
for module in sounddevice scipy numpy pyperclip pynput dotenv google.genai; do
    if [[ -n "$PYTHON" ]] && "$PYTHON" -c "import $module" >/dev/null 2>&1; then
        pass "$module"
    else
        fail "$module"
    fi
done

echo
echo "3. Online transcription backends:"
READY=0
if [[ -n "$PYTHON" ]] && PYTHONPATH="$SCRIPT_DIR" "$PYTHON" - <<'PY' >/dev/null 2>&1
import codex_transcribe
codex_transcribe.headers()
PY
then
    pass "Codex/ChatGPT sign-in available"
    READY=$((READY + 1))
else
    note "Codex/ChatGPT sign-in unavailable"
fi

if [[ -n "$PYTHON" ]] && PYTHONPATH="$SCRIPT_DIR" "$PYTHON" - <<'PY' >/dev/null 2>&1
import sys
import cloud_transcribe
sys.exit(0 if cloud_transcribe.openrouter_key() else 1)
PY
then
    pass "OpenRouter key available"
    READY=$((READY + 1))
else
    note "OpenRouter key unavailable"
fi

if (( READY == 0 )); then
    fail "no online transcription backend is available"
fi

echo
echo "4. Local transcription:"
pass "local Whisper and Parakeet are disabled"

echo
echo "=== Result ==="
if (( FAILURES == 0 )); then
    echo "✓ Online transcription setup is ready"
    exit 0
fi

echo "✗ $FAILURES required check(s) failed."
exit 1
