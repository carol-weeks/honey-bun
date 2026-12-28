#!/usr/bin/env bash
# Uses the phone version like a person, without a window, in two browser engines side by side.
#   nix-shell tests/phone.nix --run tests/phone_test.sh
# Honey Bun. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
set -euo pipefail
cd "$(dirname "$0")/.."
w=$(mktemp -d /tmp/hbp.XXXX); chmod 700 "$w"; mkdir -m700 "$w/home" "$w/run"
unset DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS
export HOME="$w/home" XDG_RUNTIME_DIR="$w/run" XDG_CONFIG_HOME="$w/home/c" XDG_CACHE_HOME="$w/home/k" XDG_DATA_HOME="$w/home/d"
pids=(); for b in ${*:-chrome webkit}; do W="$w" timeout 100 python3 tests/phone_test.py "$b" > "$w/$b.log" 2>&1 & pids+=($!); done
bad=0; for p in "${pids[@]}"; do wait "$p" || bad=1; done
for b in ${*:-chrome webkit}; do echo "== $b"; tail -n "${LINES_SHOWN:-45}" "$w/$b.log"; done
[ $bad = 0 ] && rm -rf "$w" || echo "Kept for a look: $w"
exit $bad
