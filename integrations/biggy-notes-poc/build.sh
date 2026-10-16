#!/bin/zsh
set -eu
TASK_ROOT="${0:A:h}"
APP_PATH="$TASK_ROOT/build/Biggy Notes POC.app"
mkdir -p "$APP_PATH/Contents/MacOS" "$APP_PATH/Contents/Resources" "$TASK_ROOT/build/module-cache"
xcrun swiftc -parse-as-library -swift-version 6 \
  -module-cache-path "$TASK_ROOT/build/module-cache" \
  -framework SwiftUI -framework AppKit \
  "$TASK_ROOT"/Sources/*.swift \
  -o "$APP_PATH/Contents/MacOS/BiggyNotesPOC"
cp "$TASK_ROOT/Resources/Info.plist" "$APP_PATH/Contents/Info.plist"
codesign --force --sign - "$APP_PATH"
codesign --verify --strict "$APP_PATH"
echo "$APP_PATH"
