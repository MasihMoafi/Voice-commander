#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEST_ROOT="$(mktemp -d)"
trap 'rm -rf "$TEST_ROOT"' EXIT

export HOME="$TEST_ROOT/home"
mkdir -p "$HOME"

"$ROOT/install-launcher.sh"

test "$(readlink "$HOME/.local/bin/whispertype")" = "$ROOT/whispertype"
test "$(readlink "$HOME/.local/bin/vc")" = "$ROOT/whispertype"
grep -Fq "Exec=\"$HOME/.local/bin/whispertype\" start" "$HOME/.local/share/applications/whispertype.desktop"
grep -Fq "Terminal=true" "$HOME/.local/share/applications/whispertype.desktop"

"$HOME/.local/bin/whispertype" --help | grep -Fq "Usage: whispertype"
WHISPERTYPE_RECORDINGS_DIR="$TEST_ROOT/recordings" "$HOME/.local/bin/whispertype" recordings | grep -Fq "none yet"
if "$HOME/.local/bin/whispertype" unknown-command >/dev/null 2>&1; then
    echo "unknown commands must fail" >&2
    exit 1
fi

# The installed symlink resolves back to this checkout, and installation is safe to repeat.
"$HOME/.local/bin/vc" install-launcher
test "$(readlink "$HOME/.local/bin/vc")" = "$ROOT/whispertype"

# One engine at a time: a running engine without switching support must never be replaced.
export XDG_RUNTIME_DIR="$TEST_ROOT/run" WHISPERTYPE_ENGINE="sleep 30" WHISPERTYPE_BACKEND="codex"
mkdir -p "$XDG_RUNTIME_DIR"
"$HOME/.local/bin/whispertype" status | grep -Fq "stopped"
"$HOME/.local/bin/whispertype" start --background >/dev/null
"$HOME/.local/bin/whispertype" status | grep -Fq "running"
"$HOME/.local/bin/whispertype" status --json | jq -e '.running == true and (.pid | type) == "number"' >/dev/null
if "$HOME/.local/bin/whispertype" start >/dev/null 2>&1; then
    echo "second engine must be refused" >&2
    exit 1
fi
"$HOME/.local/bin/whispertype" stop >/dev/null
"$HOME/.local/bin/whispertype" status --json | jq -e '.running == false' >/dev/null

# Capture all output so an early grep exit cannot break the menu's pipe.
menu="$(printf '6\n' | "$HOME/.local/bin/whispertype" menu 2>&1)"
grep -Fq "OpenRouter" <<<"$menu"
grep -Fq "6) Quit" <<<"$menu"
if grep -Fq "Choose A or a number from the list." <<<"$menu"; then exit 1; fi

echo "launcher contract passed"
