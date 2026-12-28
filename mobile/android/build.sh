#!/usr/bin/env bash
# Build Honey Bun for Android: cd mobile/android && nix-shell sdk.nix --run ./build.sh
# Makes build/HoneyBun.apk. The signing key lives outside the repository:
# $HONEY_BUN_KEYSTORE (default ~/.local/share/android-keys/honeybun.keystore, made on the first build,
# with its password in the .password file beside it). Keep it: updates must be signed with the same key.
set -euo pipefail
cd "$(dirname "$0")"
BT=$ANDROID_HOME/build-tools/35.0.0
JAR=$ANDROID_HOME/platforms/android-35/android.jar
VERSION_NAME=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' ../../honey_bun/__init__.py)
IFS=. read -r a b c <<< "$VERSION_NAME"; VERSION_CODE=$((a * 10000 + b * 100 + c))
KS=${HONEY_BUN_KEYSTORE:-$HOME/.local/share/android-keys/honeybun.keystore}
rm -rf build && mkdir -p build/gen build/classes build/dex
"$BT/aapt2" compile --dir res -o build/res.zip
"$BT/aapt2" link -I "$JAR" --manifest AndroidManifest.xml --java build/gen \
  --min-sdk-version 29 --target-sdk-version 35 \
  --version-code "$VERSION_CODE" --version-name "$VERSION_NAME" \
  -o build/unsigned.apk build/res.zip
javac -nowarn --release 11 -encoding UTF-8 -classpath "$JAR" -d build/classes $(find src build/gen -name '*.java')
"$BT/d8" --release --min-api 29 --lib "$JAR" --output build/dex $(find build/classes -name '*.class')
(cd build/dex && zip -q ../unsigned.apk classes.dex)
"$BT/zipalign" -f -p 4 build/unsigned.apk build/aligned.apk
if [ ! -f "$KS" ]; then
  mkdir -p "$(dirname "$KS")"; chmod 700 "$(dirname "$KS")"
  (umask 077; head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' > "$KS.password")
  keytool -genkeypair -keystore "$KS" -storepass "$(cat "$KS.password")" -keypass "$(cat "$KS.password")" \
    -alias honeybun -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=Honey Bun" >/dev/null 2>&1
  chmod 600 "$KS"
fi
"$BT/apksigner" sign --ks "$KS" --ks-key-alias honeybun --ks-pass file:"$KS.password" \
  --out build/HoneyBun.apk build/aligned.apk
"$BT/apksigner" verify build/HoneyBun.apk
echo "Built build/HoneyBun.apk"
