#!/usr/bin/env bash
# Runs all tests, in groups side by side. Any arguments name the groups to run.
# Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
cd "$(dirname "$0")/.." || exit 1
logs=$(mktemp -d) || exit 1
groups=("$@")
[ $# -gt 0 ] || groups=(ServerTests MailTests AddressTests SyncTests)
names=$(python3 - "${groups[@]}" <<'P'
import sys, unittest
sys.path.insert(0, "tests")
import test_share
for g in sys.argv[1:]:
    for n in unittest.TestLoader().getTestCaseNames(getattr(test_share, g)):
        print(f"{g}.{n}")
P
) || exit 1
# Six groups at the most, so the computer stays quick for other work.
i=0; declare -A part
for n in $names; do part[$((i % 6))]+=" $n"; i=$((i + 1)); done
pids=(); for k in "${!part[@]}"; do
  # shellcheck disable=SC2086
  (cd tests && exec python3 -W ignore test_share.py ${part[$k]}) > "$logs/$k" 2>&1 & pids+=($!)
done
bad=0; for p in "${pids[@]}"; do wait "$p" || bad=1; done
if [ $bad = 1 ]; then grep -h -v '^\.*$' "$logs"/*; fi
grep -h -E '^(Ran|OK|FAILED)' "$logs"/* | sort | uniq -c
echo "$i tests started"; rm -r "$logs"; exit $bad
