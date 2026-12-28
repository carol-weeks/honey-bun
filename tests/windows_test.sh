#!/usr/bin/env bash
# Runs the finished Windows version under Wine, on a hidden screen with its own
# home, and checks that it joins, shows its window and keeps files up to date.
# Build it first (windows/build.sh). Wine is not Windows: this finds missing
# parts and wrong paths, not everything a real Windows would.
# Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
w=$(mktemp -d /tmp/sswin.XXXX); chmod 700 "$w"; mkdir -m700 "$w/run" "$w/home"
unset DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS
export HOME="$w/home" XDG_RUNTIME_DIR="$w/run" WINEPREFIX="$w/wine" W="$w"
export XDG_CONFIG_HOME="$HOME/c" XDG_DATA_HOME="$HOME/d" XDG_CACHE_HOME="$HOME/k"
export PULSE_SERVER=unix:/nonexistent DBUS_SYSTEM_BUS_ADDRESS="unix:path=$w/run/none"
export WINEDEBUG=-all WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree=d;mshtml=d"
mkfifo "$w/number"
Xvfb -displayfd 5 -screen 0 1280x800x24 -nolisten tcp 5> "$w/number" 2> "$w/xvfb.log" &
xvfb=$!
trap 'wineserver -k 2>/dev/null || true; kill $xvfb 2>/dev/null || true' EXIT
read -r -t 20 number < "$w/number"; export DISPLAY=":$number"
cd "$here"
bad=0; python3 tests/windows_test.py || bad=1
wineserver -k || true
[ $bad = 0 ] && { sleep 1; rm -rf "$w"; } || echo "Kept for a look: $w"
exit $bad
