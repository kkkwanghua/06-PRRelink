#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_DIR"

PY="${PRRELINK_PYTHON:-}"
if [ -z "$PY" ]; then
  for cand in \
    "$HOME/.workbuddy/binaries/python/versions/3.13.12/bin/python3" \
    "/Library/Frameworks/Python.framework/Versions/Current/bin/python3" \
    "/opt/homebrew/bin/python3" \
    "/usr/local/bin/python3" \
    "$(command -v python3 2>/dev/null || true)"; do
    if [ -n "$cand" ] && [ -x "$cand" ] && "$cand" -c "import tkinter; assert tkinter.TkVersion >= 8.6" >/dev/null 2>&1; then
      PY="$cand"
      break
    fi
  done
fi

if [ -z "$PY" ]; then
  echo "错误：未找到带 Tk >= 8.6 的 Python，请通过 PRRELINK_PYTHON 指定。" >&2
  exit 1
fi

PY_ROOT="$(cd "$(dirname "$PY")/.." && pwd)"
exec "$PY" "$SCRIPT_DIR/build_standalone.py" --python "$PY_ROOT" "$@"
