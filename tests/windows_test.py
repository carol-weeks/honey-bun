"""Run by windows_test.sh, never by hand."""
import glob
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from family_sharing import api, server  # noqa: E402

W, PASSWORD = os.environ["W"], "purple horse battery"
assert os.environ["WINEPREFIX"].startswith("/tmp/")


def until(what, test, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        got = test()
        if got:
            print("ok:", what, flush=True)
            return got
        time.sleep(0.3)
    subprocess.run(["import", "-window", "root", W + "/screen.png"], check=False)
    raise SystemExit("FAILED: " + what)


def wine(*args, **more):
    return subprocess.run(["wine", *args], capture_output=True, text=True,
                          timeout=120, **more)


httpd = server.make_server("127.0.0.1", 0, W + "/srv", reserve=0)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
address = f"http://127.0.0.1:{httpd.server_address[1]}"


def join(username, name, code):
    c = api.Client(address)
    c.token = c.post("/api/join", code=code, username=username, name=name,
                     password=PASSWORD)["token"]
    return c


carol = join("carol", "Carol", open(httpd.store.setup_file).read())
josh = join("josh", "Josh", carol.post("/api/invites")["code"])
fid = carol.post("/api/folders", name="Family")["id"]
carol.post(f"/api/folders/{fid}/share", username="josh", role="edit")
josh.post(f"/api/folders/{fid}/answer", yes=True)
note = W + "/note.txt"
with open(note, "w") as f:
    f.write("from Sona")
carol.upload(fid, "Letters/å note.txt", note, 0)

r = wine("wineboot", "-i")
r = wine(os.path.join(HERE, "..", "windows", "build", "FamilySharing-Setup.exe"), "/S")
user = until("the Windows user", lambda: [
    d for d in glob.glob(W + "/wine/drive_c/users/*") if not d.endswith("Public")])[0]
app = os.path.join(user, "AppData/Local/Programs/Family Sharing")
until("installed", lambda: os.path.exists(app + "/FamilySharing.exe")
      and os.path.exists(app + "/Uninstall.exe"))
r = wine(app + "/python/python.exe", "-c", "import sys; sys.path.insert(0, r'"
         "app'); import ssl, sqlite3, hashlib, winsound, certifi, wx; from family_sharing "
         "import app, api, system; api.tls(); hashlib.scrypt(b'x', salt=b'y'*16, "
         "n=2**14, r=8, p=1); import ctypes; ctypes.WinDLL(system.HERE + "
         "r'\\nvdaControllerClient.dll'); print('fine', wx.version())", cwd=app)
print(r.stdout.strip(), r.stderr[-1500:])
assert "fine" in r.stdout
data = os.path.join(user, "AppData/Local/Family Sharing Data")
os.makedirs(data)
with open(data + "/settings.json", "w") as f:
    json.dump({"address": address, "token": josh.token, "username": "josh",
               "start_with_computer": False, "told_closing": True}, f)
p = subprocess.Popen(["wine", app + "/FamilySharing.exe"], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
root = os.path.join(user, "Family Sharing")
until("the file from Sona is on Windows", lambda: os.path.exists(
    root + "/Family/Letters/å note.txt"))
assert open(root + "/Family/Letters/å note.txt").read() == "from Sona"
with open(root + "/Family/windows.txt", "w") as f:
    f.write("from Windows")
until("the file from Windows is on the server", lambda: "windows.txt" in [
    x["path"] for x in carol.get(f"/api/folders/{fid}/files")["files"]])
os.rename(root + "/Family/windows.txt", root + "/Family/Letters/Windows.txt")
until("moved", lambda: "Letters/Windows.txt" in [
    x["path"] for x in carol.get(f"/api/folders/{fid}/files")["files"]])
carol.post(f"/api/folders/{fid}/delete", path="Letters/å note.txt")
until("deleted on Windows too", lambda: not os.path.exists(
    root + "/Family/Letters/å note.txt"))
assert glob.glob(data + "/accounts/*/kept/*/Family/*")
until("the window", lambda: subprocess.run(
    ["xdotool", "search", "--onlyvisible", "--name", "^Family Sharing$"],
    capture_output=True, text=True).stdout.strip())
time.sleep(1)
subprocess.run(["import", "-window", "root", os.environ.get(
    "PICTURE", W + "/screen.png")], check=False)
wine(app + "/Uninstall.exe", "/S", "_?=" + "C:" + app.split("drive_c")[1].replace(
    "/", "\\"))
until("quit when asked, and uninstalled", lambda: not os.path.exists(app + "/app"))
assert os.path.exists(root + "/Family/Letters/Windows.txt"), "the files stay"
httpd.shutdown()
print("The Windows test passed.")
