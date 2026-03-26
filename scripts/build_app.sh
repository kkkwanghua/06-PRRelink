#!/bin/zsh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

cd "$PROJECT_DIR"

rm -rf build dist PRRelink.spec

python3 -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name PRRelink \
  --osx-bundle-identifier com.kkkwanghua.prrelink \
  main.py

echo "Built app: $PROJECT_DIR/dist/PRRelink.app"
