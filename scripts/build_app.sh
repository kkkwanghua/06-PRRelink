#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_DIR"

PY="${PRRELINK_PYTHON:-python3}"
if ! "$PY" -c "import PyInstaller" >/dev/null 2>&1; then
  echo "错误：当前 Python ($PY) 未安装 PyInstaller，请先运行 $PY -m pip install pyinstaller" >&2
  exit 1
fi

VERSION="$("$PY" - <<'PY'
from prrelink.version import __version__
print(__version__)
PY
)"
APP_NAME="PRRelink-v${VERSION}"

/bin/rm -rf build PRRelink.spec "${APP_NAME}.spec"
if [ -d dist ]; then
  find dist -mindepth 1 -maxdepth 1 -exec /bin/rm -rf {} +
else
  mkdir -p dist
fi

if [ ! -f "$PROJECT_DIR/assets/PRRelink.icns" ]; then
  "$PY" "$SCRIPT_DIR/generate_icon_assets.py"
fi

"$PY" -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "$APP_NAME" \
  --osx-bundle-identifier com.kkkwanghua.prrelink \
  --icon "$PROJECT_DIR/assets/PRRelink.icns" \
  main.py

APP_BUNDLE="$PROJECT_DIR/dist/${APP_NAME}.app"
if [ -d "$APP_BUNDLE" ]; then
  xattr -cr "$APP_BUNDLE" 2>/dev/null || true
  codesign --force --deep --sign - "$APP_BUNDLE"
fi

echo "Built app: $APP_BUNDLE"
