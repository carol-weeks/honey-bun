"""Uses the Android app on an emulator that is running already, with TalkBack on, and
reads what TalkBack says. Usage: ADB=path/to/adb python3 tests/android_test.py SERIAL APK
Honey Bun. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later."""
import atexit
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from honey_bun import api, server  # noqa: E402

ADB, SERIAL, APK = os.environ.get("ADB", "adb"), sys.argv[1], sys.argv[2]
APP, PASSWORD = "org.sona.honeybun", "purplehorsebattery"
PICS = os.environ.get("PICTURES")
TALKBACK = "com.google.android.marvin.talkback/com.google.android.marvin.talkback.TalkBackService"
tmp = tempfile.mkdtemp(prefix="honey-bun-android-")
atexit.register(shutil.rmtree, tmp, ignore_errors=True)
httpd = server.make_server("127.0.0.1", 0, tmp + "/srv", reserve=0)
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()


def adb(*a, text=True):
    return subprocess.run([ADB, "-s", SERIAL, *a], capture_output=True, text=text,
                          timeout=60).stdout


def shell(line):
    return adb("shell", line)


seen_log = 0


def log(fresh=False):
    """What the phone wrote since the last fresh start. (Clearing the log can hang.)"""
    global seen_log
    lines = adb("logcat", "-d").splitlines()
    if fresh:
        seen_log = len(lines)
    return "\n".join(lines[seen_log:])


def nodes():
    for _ in range(6):
        shell("uiautomator dump /sdcard/w.xml")
        try:
            return [n.attrib for n in ET.fromstring(adb(
                "exec-out", "cat", "/sdcard/w.xml")).iter("node")]
        except ET.ParseError:
            time.sleep(0.4)
    return []


def words(n):
    return " ".join(x for x in (n.get("text"), n.get("content-desc"), n.get("hint")) if x)


def ok(what, good=True):
    if not good:
        raise SystemExit("FAILED: " + what)
    print("ok:", what, flush=True)


def find(pattern, kind="", tries=15):
    ns = []
    for _ in range(tries):
        ns = nodes()
        for n in ns:
            if re.search(pattern, words(n)) and kind in n["class"]:
                return n
        time.sleep(0.5)
    if PICS:
        open(PICS + "/android-failed.png", "wb").write(
            adb("exec-out", "screencap", "-p", text=False))
    raise SystemExit("FAILED: did not find %r. On the screen: %s" % (
        pattern, " | ".join(filter(None, map(words, ns)))))


def talkback(on):
    """TalkBack writes what it says to the phone's log when its log level says so."""
    package = TALKBACK.split("/")[0]
    prefs = f"/data/user_de/0/{package}/shared_prefs/{package}_preferences.xml"

    def switch(on):
        shell("settings put secure enabled_accessibility_services " + (TALKBACK if on else "''"))
        shell("settings put secure accessibility_enabled " + str(int(on)))
        time.sleep(1)

    if not on:
        return switch(False)
    shell(f"pm grant {package} android.permission.POST_NOTIFICATIONS")
    for _ in range(4):
        log(fresh=True)
        switch(True)
        for _ in range(12):       # the very first start is slow
            time.sleep(1)
            if any("TalkBack on" in x for x in heard()):
                return time.sleep(2)
        switch(False)
        shell(f"am force-stop {package}")
        if "pref_log_level" not in shell(f"cat {prefs}"):
            shell(f"sed -i 's|</map>|<string name=\"pref_log_level\">2</string></map>|' {prefs}")
    raise SystemExit("FAILED: TalkBack does not start. " + shell(f"ls -l {prefs}"))


def heard():
    return re.findall(r'Speaking fragment text="(.*?)", utteranceId', log())


def key(*codes):
    """Presses keys on the phone's own keyboard. (TalkBack does not get those from "input".)"""
    line = "".join(f"sendevent {KEYBOARD} 1 {c} {v}; sendevent {KEYBOARD} 0 0 0; "
                   for v, cs in ((1, codes), (0, codes[::-1])) for c in cs)
    shell(line)


def tap(pattern, kind=""):
    """Scrolls to it if needed, and touches it. TalkBack is off for this."""
    for _ in range(9):
        n = find(pattern, kind) if _ == 0 else next(
            (m for m in nodes() if re.search(pattern, words(m)) and kind in m["class"]), None)
        x1, y1, x2, y2 = map(int, re.findall(r"-?\d+", n["bounds"])) if n else (0, 0, 0, 0)
        if n and x2 > x1 and y2 - y1 > 40:
            shell(f"input tap {(x1 + x2) // 2} {(y1 + y2) // 2}")
            time.sleep(0.8)
            return
        shell("input swipe 1040 1300 1040 700 250")
        time.sleep(0.5)
    raise SystemExit(f"FAILED: could not reach {pattern}")


def write(pattern, text):
    tap(pattern, "EditText")
    shell("input text " + text)
    time.sleep(0.3)
    if "mInputShown=true" in shell("dumpsys input_method"):
        shell("input keyevent 111")
        time.sleep(0.5)


carol = api.Client(f"http://127.0.0.1:{port}")
carol.token = carol.post("/api/join", code=open(httpd.store.setup_file).read(),
                         username="carol", name="Carol", password=PASSWORD)["token"]
josh = api.Client(carol.address)
josh.token = josh.post("/api/join", code=carol.post("/api/invites")["code"],
                       username="josh", name="Josh", password=PASSWORD)["token"]
fid = carol.post("/api/folders", name="Family")["id"]
carol.post(f"/api/folders/{fid}/share", username="josh", role="edit")
note = tmp + "/note.txt"
with open(note, "w") as f:
    f.write("hello from Carol")
carol.upload(fid, "note.txt", note, 0)

adb("root")
time.sleep(1)
adb("wait-for-device")
shell("for s in window_animation_scale transition_animation_scale animator_duration_scale; "
      "do settings put global $s 0; done")
KEYBOARD = re.findall(r"(/dev/input/event\d+)\n +name: +\"qwerty2\"", shell("getevent -pl"))[0]
adb("uninstall", APP)
adb("reverse", f"tcp:{port}", f"tcp:{port}")
shell("rm -f /sdcard/Download/note.txt /sdcard/Download/phone.txt")
shell("echo from-the-phone > /sdcard/Download/phone.txt")
log(fresh=True)
ok("installs", "Success" in adb("install", "-r", APK))
shell(f"am start -W -n {APP}/.MainActivity")
find("Address of the server")
write("", "http://example.org")
tap("^Connect$", "Button")
find("has to start with https")
ok("an unsafe address is refused")
box = find("", "EditText")
tap("", "EditText")
shell("input keycombination 113 29")
shell("input text " + f"127.0.0.1:{port}")
shell("input keyevent 66")
find("Sign in to Honey Bun")
ok("connects")
inputs = [n for n in nodes() if "EditText" in n["class"]]
write("User name|", "josh") if not any("User name" in words(n) for n in inputs) \
    else write("User name", "josh")
n = [m for m in nodes() if "EditText" in m["class"]][1]
x1, y1, x2, y2 = map(int, re.findall(r"\d+", n["bounds"]))
shell(f"input tap {(x1 + x2) // 2} {(y1 + y2) // 2}")
shell("input text " + PASSWORD)
shell("input keyevent 66")
find("Invitation: Carol wants to share Family")
ok("signs in, and shows the invitation")
if PICS:
    open(PICS + "/android.png", "wb").write(adb("exec-out", "screencap", "-p", text=False))

# With TalkBack: what does it say? The app is opened with TalkBack on already.
shell("am force-stop " + APP)
talkback(True)
log(fresh=True)
shell(f"am start -W -n {APP}/.MainActivity")
time.sleep(4)
for _ in range(9):            # Alt and the right arrow go to the next thing
    key(56, 106)
    time.sleep(1)
said = heard()
print("TalkBack said:", " | ".join(said))
ok("TalkBack reads the invitation",
   any("Invitation: Carol wants to share Family with you" in x for x in said))
ok("TalkBack reads the button", any("New shared folder" in x for x in said))
log(fresh=True)
carol.post(f"/api/folders/{carol.post('/api/folders', name='Songs')['id']}/share",
           username="josh", role="view")
for _ in range(16):
    time.sleep(0.5)
    said = heard()
    if any("share Songs with you. It is in Shared folders" in x for x in said):
        break
print("TalkBack said:", " | ".join(said))
ok("TalkBack says a new invitation by itself",
   any("share Songs with you. It is in Shared folders" in x for x in said))
talkback(False)

shell(f"am start -W -n {APP}/.MainActivity")
tap("Invitation: Carol wants to share Family")
tap("Yes, join", "Button")
tap("Family, from Carol")
tap("note.txt, 16 bytes, from Carol")
tap("Open or save this file")
find("note.txt is saved in Downloads")
ok("saves a file", "hello from Carol" in shell("cat /sdcard/Download/note.txt"))
tap("^Close$", "Button")
shell("input keyevent 4")
tap("Add files from this phone|Choose File|No file", "Button")
find("phone.txt|Recent|Downloads|Search")
if not any("phone.txt" in words(n) for n in nodes()):
    tap("Show roots")
    tap("^Downloads$")
tap("phone.txt")
time.sleep(0.5)
if any(words(n) in ("SELECT", "Select", "Open", "OPEN") for n in nodes()):
    tap("^(SELECT|Select|Open|OPEN)$")
find("phone.txt, 15 bytes, from Josh")
ok("sends a file", any(r["path"] == "phone.txt" for r in carol.get(
    f"/api/folders/{fid}/files")["files"]))
shell("am force-stop " + APP)
shell(f"am start -W -n {APP}/.MainActivity")
find("Family, from Carol")
ok("is still signed in after a new start")
shell("input keyevent 4")
find("Change the address of the server")
ok("Back at the start asks what to do")
bad = [x for x in adb("logcat", "-d", "-b", "crash").splitlines() if "Process: " + APP in x]
bad += [x for x in adb("logcat", "-d").splitlines() if " chromium: " in x and "Uncaught" in x]
ok("no crashes " + " ".join(bad), not bad)
adb("reverse", "--remove-all")
adb("uninstall", APP)
print("The Android test passed.")
