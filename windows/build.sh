#!/usr/bin/env bash
# Builds Family Sharing for Windows on Linux:
#   nix-shell windows/shell.nix --run windows/build.sh
# Makes FamilySharing-Setup.exe and FamilySharing-Windows.zip in windows/build. The app
# is the same Python program as on Sona, with its own small Python for Windows.
# Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
set -euo pipefail
cd "$(dirname "$0")"
VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' ../family_sharing/__init__.py)
PY=3.13.11
D=build/FamilySharing
mkdir -p cache; rm -rf build; mkdir -p "$D/python/Lib/site-packages" "$D/app"

get() {   # get FILE URL SHA256: download once, check every time
  [ -f "cache/$1" ] || { curl -fsSL --retry 3 -o "cache/$1.part" "$2"; mv "cache/$1.part" "cache/$1"; }
  echo "$3  cache/$1" | sha256sum -c --quiet - || { echo "$1 is not the file it should be"; exit 1; }
}
while read -r file sum url; do get "$file" "$url" "$sum"; done < downloads.txt

unzip -q "cache/python-$PY-embed-amd64.zip" -d "$D/python"
printf 'python313.zip\r\n.\r\nLib\\site-packages\r\nimport site\r\n' > "$D/python/python313._pth"
for w in cache/*.whl; do unzip -qo "$w" -d "$D/python/Lib/site-packages"; done
# Parts of wxPython that the app does not use.
rm -rf "$D"/python/Lib/site-packages/wx/{demo,locale,py,tools,lib,svg,include}
rm -f "$D"/python/Lib/site-packages/wx/{*.pyi,_stc*,_html2*,_propgrid*,_ribbon*,_glcanvas*,_media*,_richtext*,_aui*}

cp -r ../family_sharing ../data "$D/app/"
find "$D/app" -name __pycache__ -prune -exec rm -r {} +
rm -f "$D/app/data/family-sharing.desktop"
cp ../LICENSE "$D/LICENSE.txt"
sed 's/$/\r/' ../data/GUIDE.txt > "$D/Guide.txt"
unzip -qj cache/nvda_controllerClient.zip x64/nvdaControllerClient.dll -d "$D/app/family_sharing"
unzip -qp cache/nvda_controllerClient.zip license.txt > "$D/app/nvdaControllerClient-license.txt"

magick -size 256x256 xc:'#6a2c91' -fill white -gravity center -pointsize 130 -annotate 0 'FS' \
  -define icon:auto-resize=256,64,48,32,16 build/icon.ico
cp build/icon.ico "$D/icon.ico"
x86_64-w64-mingw32-windres launcher.rc -O coff -o build/launcher.res
x86_64-w64-mingw32-gcc -O2 -Wall -municode -mwindows -static -o "$D/FamilySharing.exe" launcher.c build/launcher.res
(cd build && zip -qr9 FamilySharing-Windows.zip FamilySharing) &
makensis -V2 -DSRC=build/FamilySharing -DOUT=build/FamilySharing-Setup.exe -DVERSION="$VERSION" -NOCD installer.nsi
wait $!
ls -l build/*.exe build/*.zip
