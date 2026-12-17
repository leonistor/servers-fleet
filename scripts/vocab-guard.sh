#!/usr/bin/env bash
# Vocabulary guard: the docs terminology standard lives in vocabulary.json; AGENTS.md carries its table.
set -euo pipefail
cd "$(dirname "$0")/.."

if command -v vocab >/dev/null 2>&1; then
  vocab check --config vocabulary.json
  vocab table --check AGENTS.md --config vocabulary.json
else
  VOCAB_REPO="${VOCAB_REPO:-/Users/leo/work/vocab}"
  bun "$VOCAB_REPO/src/cli.ts" check --config vocabulary.json
  bun "$VOCAB_REPO/src/cli.ts" table --check AGENTS.md --config vocabulary.json
fi
