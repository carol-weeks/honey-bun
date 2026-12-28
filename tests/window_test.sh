#!/usr/bin/env bash
# Presses real keys in the real window, on a hidden screen, and checks what a
# screen reader gets. Safe beside a running screen reader: it has its own home,
# runtime folder, display, D-Bus and accessibility bus, and stand-ins for
# everything that speaks, plays or opens something.
#   nix-shell --run "tests/window_test.sh first"    (or: daily, signup)
# Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
w=$(mktemp -d /tmp/ssw.XXXX); chmod 700 "$w"
mkdir -m700 "$w/run" "$w/home" "$w/bin"
for n in spd-say pw-play xdg-open xdg-email; do
  printf '#!/bin/sh\necho "%s $*" >> %s/log\n' $n "$w" > "$w/bin/$n"; chmod +x "$w/bin/$n"
done
unset DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS
export HOME="$w/home" XDG_RUNTIME_DIR="$w/run"
export XDG_CONFIG_HOME="$HOME/c" XDG_DATA_HOME="$HOME/d" XDG_CACHE_HOME="$HOME/k" XDG_STATE_HOME="$HOME/s"
export PATH="$w/bin:$PATH" PULSE_SERVER=unix:/nonexistent W="$w"
export DBUS_SYSTEM_BUS_ADDRESS="unix:path=$w/run/none"
for n in spd-say pw-play xdg-open xdg-email; do
  [ "$(command -v $n)" = "$w/bin/$n" ] || { echo "The stand-in for $n is not first"; exit 1; }
done
case "$XDG_RUNTIME_DIR$HOME" in /tmp/*) ;; *) echo "not private"; exit 1;; esac
cd "$here"
bad=0
# Xvfb picks a free display by itself, so two tests can run side by side.
mkfifo "$w/number"
Xvfb -displayfd 5 -screen 0 1280x800x24 -nolisten tcp 5> "$w/number" 2> "$w/xvfb.log" &
xvfb=$!
trap 'kill $xvfb 2>/dev/null || true' EXIT
read -r -t 20 number < "$w/number"
DISPLAY=":$number" timeout 100 dbus-run-session -- \
  python3 tests/window_test.py "$1" > "$w/out" 2>&1 || bad=1
grep -v -E 'dbus-daemon|SpiRegistry|Gtk-Message' "$w/out" | tail -40
[ $bad = 0 ] && rm -rf "$w" || echo "Kept for a look: $w"
exit $bad
