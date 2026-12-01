#!/usr/bin/env bash
# test_focus.sh — run one test and surface its traceback frames as localization seeds.
#
# Usage:
#   test_focus.sh "pkg/tests/test_mod.py::TestClass::test_case"   # run a specific test
#   test_focus.sh "pkg/tests/test_mod.py"                          # run a test file
#   test_focus.sh                                                  # list likely test files
#
# The failing-test traceback is TRACE-GRAG's highest-signal localization evidence:
# the symptom is at the top of the stack, the cause is usually one or two frames below.
# This script runs the target with a short traceback and then prints the ordered
# "file:line in function" frames so the agent can seed graph + read steps from them.
set -uo pipefail

cd /workspace 2>/dev/null || cd .

TARGET="${1:-}"

if [ -z "$TARGET" ]; then
  echo "# No test target given. Candidate test files:"
  # Prefer ripgrep, fall back to find.
  if command -v rg >/dev/null 2>&1; then
    rg --files -g '**/test_*.py' -g '**/*_test.py' -g '**/tests/**/*.py' 2>/dev/null | head -50
  else
    find . -type f \( -name 'test_*.py' -o -name '*_test.py' \) 2>/dev/null \
      | grep -v '/.git/' | head -50
  fi
  exit 0
fi

echo "# Running: $TARGET"
RAW=""
if command -v pytest >/dev/null 2>&1 || python -c 'import pytest' >/dev/null 2>&1; then
  RAW="$(python -m pytest "$TARGET" -x -q --no-header --tb=short 2>&1)"
else
  # unittest fallback: turn a pytest-style path::Class::test into a dotted module path.
  MOD="$(printf '%s' "$TARGET" | sed -e 's#\.py##' -e 's#/#.#g' -e 's#::#.#g')"
  RAW="$(python -m unittest "$MOD" -v 2>&1)"
fi

printf '%s\n' "$RAW"

echo
echo "# ---- Localization seeds (stack frames, innermost last) ----"
# Extract 'File "path", line N, in func' frames and normalize repo-relative paths.
printf '%s\n' "$RAW" \
  | grep -E '^[[:space:]]*File "' \
  | sed -E 's/^[[:space:]]*File "([^"]+)", line ([0-9]+), in (.*)$/\1:\2 in \3/' \
  | sed -E "s#$(pwd)/##" \
  | grep -vE '/(site-packages|dist-packages|lib/python[0-9.]+)/' \
  || echo "(no in-repo frames found; try a more specific test or inspect the error above)"
