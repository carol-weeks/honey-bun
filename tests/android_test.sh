#!/usr/bin/env bash
# Starts a pretend Android phone without a window or sound, and runs android_test.py.
#   SDK=path/to/android-sdk PYTHON3=python3 tests/android_test.sh
# Honey Bun. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
set -euo pipefail
cd "$(dirname "$0")/.."
w=$(mktemp -d /tmp/hba.XXXX); chmod 700 "$w"; mkdir -m700 "$w/home" "$w/run" "$w/avd"
unset DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS
export HOME="$w/home" XDG_RUNTIME_DIR="$w/run" ANDROID_USER_HOME="$w/home/.android" ANDROID_AVD_HOME="$w/avd"
export ANDROID_HOME="$SDK" ANDROID_SDK_ROOT="$SDK" ANDROID_ADB_SERVER_PORT=5581 PULSE_SERVER=unix:/nonexistent
image=system-images/android-35/google_apis/x86_64
[ -d "$SDK/$image" ] || { echo "The phone image is missing"; exit 1; }
mkdir -p "$w/avd/hb.avd"
printf 'avd.ini.encoding=UTF-8\npath=%s\ntarget=android-35\n' "$w/avd/hb.avd" > "$w/avd/hb.ini"
cat > "$w/avd/hb.avd/config.ini" <<C
AvdId=hb
abi.type=x86_64
hw.cpu.arch=x86_64
hw.cpu.ncore=4
hw.ramSize=3072
hw.lcd.density=440
hw.lcd.width=1080
hw.lcd.height=2340
hw.keyboard=yes
hw.audioInput=no
hw.audioOutput=no
disk.dataPartition.size=4G
image.sysdir.1=$image/
tag.id=google_apis
C
"$SDK/emulator/emulator" -avd hb -no-window -no-audio -no-boot-anim -no-snapshot -no-metrics -gpu swiftshader_indirect \
  -port 5580 > "$w/emulator.log" 2>&1 &
emu=$!
ADB="$SDK/platform-tools/adb"; export ADB
trap '"$ADB" -s emulator-5580 emu kill >/dev/null 2>&1 || true; "$ADB" kill-server || true; kill $emu 2>/dev/null || true' EXIT
for _ in $(seq 120); do
  [ "$("$ADB" -s emulator-5580 shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ] && break
  kill -0 $emu 2>/dev/null || { tail -5 "$w/emulator.log"; exit 1; }
  sleep 1
done
sleep 12        # a new phone is busy for a while after it starts
bad=0; timeout 220 "${PYTHON3:-python3}" tests/android_test.py emulator-5580 "${APK:-mobile/android/build/HoneyBun.apk}" || bad=1
"$ADB" -s emulator-5580 emu kill >/dev/null 2>&1 || true; wait $emu 2>/dev/null || true
[ $bad = 0 ] && rm -rf "$w" || echo "Kept for a look: $w"
exit $bad
