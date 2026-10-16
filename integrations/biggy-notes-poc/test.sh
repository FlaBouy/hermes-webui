#!/bin/zsh
set -eu
TASK_ROOT="${0:A:h}"
mkdir -p "$TASK_ROOT/build/tests" "$TASK_ROOT/build/module-cache"
xcrun swiftc -parse-as-library -swift-version 6 -module-cache-path "$TASK_ROOT/build/module-cache" \
  "$TASK_ROOT/Sources/NotesRepository.swift" "$TASK_ROOT/Tests/RepositoryTests.swift" \
  -o "$TASK_ROOT/build/tests/repository-tests"
"$TASK_ROOT/build/tests/repository-tests"
