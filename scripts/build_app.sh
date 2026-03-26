#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
VERSION="$(python3 - <<'PY'
from prrelink.version import __version__
print(__version__)
PY
)"
APP_NAME="PRRelink-v${VERSION}"

cd "$PROJECT_DIR"

/bin/rm -rf build PRRelink.spec "${APP_NAME}.spec"
if [ -d dist ]; then
  find dist -mindepth 1 -maxdepth 1 -exec /bin/rm -rf {} +
else
  mkdir -p dist
fi

python3 "$SCRIPT_DIR/generate_icon_assets.py"

python3 -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "$APP_NAME" \
  --osx-bundle-identifier com.kkkwanghua.prrelink \
  --icon "$PROJECT_DIR/assets/PRRelink.icns" \
  --hidden-import tkinterdnd2 \
  --add-data "$PROJECT_DIR/tkinterdnd2/tkdnd:tkinterdnd2/tkdnd" \
  main.py

echo "Built app: $PROJECT_DIR/dist/${APP_NAME}.app"
