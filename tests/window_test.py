"""Run by window_test.sh, never by hand."""
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
assert os.environ["XDG_RUNTIME_DIR"].startswith("/tmp/"), "not private"
os.environ["FAMILY_SHARING_PORT"] = str(20000 + os.getpid() % 20000)
import pyatspi  # noqa: E402
from family_sharing import api, server, system  # noqa: E402

W, PASSWORD = os.environ["W"], "purple horse battery"
problems = []


def key(*keys):
    subprocess.run(["xdotool", "key", "--delay", "40", *keys], check=True)
    time.sleep(0.35)


def type_words(words):
    subprocess.run(["xdotool", "type", "--delay", "12", words], check=True)
    time.sleep(0.2)


def until(what, test, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        try:
            got = test()
        except Exception:                   # the window is changing
            got = None
        if got:
            print("ok:", what)
            return got
        time.sleep(0.2)
    subprocess.run(["import", "-window", "root", W + "/screen.png"], check=False)
    dump()
    raise SystemExit(f"FAILED: {what}")


def everything(o=None):
    if o is None:
        for a in pyatspi.Registry.getDesktop(0):
            if a and "metacity" not in (a.name or ""):
                yield from everything(a)
        return
    yield o
    for c in o:
        if c:
            yield from everything(c)


def names_of(o):
    label = [r.getTarget(i).name for r in o.getRelationSet()
             if r.getRelationType() == pyatspi.RELATION_LABELLED_BY
             for i in range(r.getNTargets())]
    return o.name or " ".join(label)


def dump():
    f = focus()
    print("focus:", f and (f.getRoleName(), names_of(f), f.parent.name))
    for o in everything():
        try:
            if o.getState().contains(pyatspi.STATE_VISIBLE):
                print("  ", o.getRoleName(), "|", names_of(o))
        except Exception:
            pass
    if os.path.exists(W + "/log"):
        print(open(W + "/log").read())


def window(title):
    return until(f"the window {title}", lambda: [
        o for o in everything() if o.getRoleName() in ("frame", "dialog", "alert")
        and title in o.name and o.getState().contains(pyatspi.STATE_ACTIVE)])[0]


def has(text):
    return any(text in (o.name or "") for o in everything())


def focus():
    for o in everything():
        if o.getState().contains(pyatspi.STATE_FOCUSED):
            return o
    return None


def check_names():
    """Everything the keyboard can reach has a name."""
    for o in everything():
        st = o.getState()
        if (st.contains(pyatspi.STATE_FOCUSABLE) and st.contains(pyatspi.STATE_VISIBLE)
                and o.getRoleName() in ("text", "password text", "table", "tree table",
                                        "push button", "button", "check box", "list")
                and not names_of(o)):
            problems.append(f"no name: {o.getRoleName()} in {o.parent.name!r}")


def spoken(words):
    return os.path.exists(W + "/log") and words in open(W + "/log").read()


wm = subprocess.Popen(["metacity", "--sm-disable"], stderr=subprocess.DEVNULL)
time.sleep(1)


def app():
    # APP=result/bin/family-sharing tests the finished package instead.
    built = os.environ.get("APP")
    return subprocess.Popen([built] if built else [
        sys.executable, os.path.join(HERE, "..", "family_sharing", "__main__.py")])


def first():
    """The very first start, on a new computer: set up everything by keys."""
    p = app()
    window("Family Sharing")
    until("the welcome", lambda: has("Join with an invitation"))
    check_names()
    key("Down", "Down", "Down", "Return")
    window("Set up Family Sharing")
    check_names()
    for words in ("Carol", "carol", PASSWORD, PASSWORD):
        type_words(words)
        key("Tab")
    key("Return")
    until("the question about starting", lambda: has("Yes, start by itself"))
    key("alt+n")
    until("the welcome message", lambda: has("Welcome, Carol"))
    key("Return")
    until("the names of the lists", lambda: [o for o in everything() if
          o.getRoleName() == "table" and o.name == "Shared folders"])
    until("My Files in the list", lambda: has("My Files, only you can see it"))
    assert system.server_running()
    settings = system.load_settings()
    assert settings["home_server"] == "here" and settings["token"]
    assert os.stat(os.path.join(system.folder("config"),
                                "settings.json")).st_mode & 0o77 == 0
    key("ctrl+i")
    window("Invite somebody")
    check_names()
    type_words("new@example.org")
    key("Return")
    until("the email is ready", lambda: has("The invitation to new@example.org is ready"))
    assert spoken("xdg-email") and spoken("/i/")
    key("Return")
    root = os.path.join(os.environ["HOME"], "Family Sharing", "My Files")
    until("the folder", lambda: os.path.isdir(root))
    with open(os.path.join(root, "hello.txt"), "w") as f:
        f.write("hello")
    until("the new file in the window", lambda: has("hello.txt, 5 bytes, from Carol"),
          30)
    key("ctrl+q")
    until("the end", lambda: p.poll() is not None)
    assert system.server_running(), "the server goes on without the window"
    assert system.stop_server()


def daily():
    """Two people: sharing, news, invitations, closing and opening again."""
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
    system.save_settings({"address": address, "token": carol.token,
                          "username": "carol", "start_with_computer": False,
                          "told_closing": True})
    p = app()
    window("Family Sharing")
    until("the folders", lambda: has("My Files, only you can see it"))
    check_names()
    key("ctrl+n")
    window("New shared folder")
    check_names()
    type_words("Family")
    key("Return")
    until("the new folder", lambda: has("Family, only you can see it"))
    until("said", lambda: spoken("Made the folder Family."))
    key("alt+d", "Home")
    f = until("the focus in the folders", focus)
    assert (f.getRoleName(), f.name) in (("table", "Shared folders"),
                                         ("table cell", f.name)), names_of(f)
    key("ctrl+shift+s")
    window("Share Family")
    check_names()
    key("Return")
    until("an address is needed", lambda: has("Please type the person's email"))
    key("Return")
    key("alt+e")
    type_words("dana@example.org")
    key("Return")
    until("the email is ready", lambda: has("The invitation to dana@example.org is"))
    assert spoken("Carol wants to share the folder Family with you")
    key("Return")
    until("waiting", lambda: has("Family, shared with dana@example.org, who has not"))
    key("ctrl+p")
    window("People in Family")
    until("in the people", lambda: has("dana@example.org, can look and change, invited"))
    key("Down", "alt+t")
    until("the question", lambda: has("Take back the invitation to dana"))
    key("alt+t")
    until("taken back", lambda: has("Family, only you can see it"))
    key("ctrl+shift+s")
    window("Share Family")
    key("Down", "Return")
    until("shared", lambda: has("Family, shared with Josh, who has not answered yet"))
    fid = josh.get("/api/folders")["invitations"][0]["id"]
    josh.post(f"/api/folders/{fid}/answer", yes=True)
    until("joined", lambda: has("Family, shared with Josh, 0 files"))
    note = W + "/note.txt"
    with open(note, "w") as out:
        out.write("a note")
    josh.upload(fid, "Letters/note.txt", note, 0)
    until("news said", lambda: spoken("Josh added Letters/note.txt, in Family."))
    until("on this computer", lambda: os.path.exists(os.path.join(
        os.environ["HOME"], "Family Sharing", "Family", "Letters", "note.txt")))
    until("in the list", lambda: has("Letters, folder, 1 file"))
    # From the folders to the files, into Letters, and open the note.
    key("Home", "Return")
    key("Home", "Return")
    until("said where", lambda: spoken("-- Letters"))
    until("inside Letters", lambda: has("note.txt, 6 bytes, from Josh, today"))
    key("Return")
    until("opened", lambda: spoken("xdg-open"))
    key("F2")
    window("Rename")
    key("ctrl+a")
    type_words("letter.txt")
    key("Return")
    until("renamed", lambda: has("letter.txt, 6 bytes, from Carol"))
    key("Delete")
    until("the question", lambda: has("Delete letter.txt for everybody"))
    key("Escape")
    key("Delete")
    until("the question again", lambda: has("Delete letter.txt for everybody"))
    check_names()
    key("alt+d")
    until("deleted", lambda: not [r for r in josh.get(
        f"/api/folders/{fid}/files")["files"] if r["kind"] == "file"])
    until("said", lambda: spoken("Deleted letter.txt."))
    key("ctrl+d")
    window("Deleted files")
    check_names()
    key("alt+b")
    until("back", lambda: [r for r in josh.get(f"/api/folders/{fid}/files")["files"]
                           if r["path"] == "Letters/letter.txt"])
    for keys, title in (("ctrl+p", "People in Family"), ("F1", "guide"),
                        ("ctrl+r", "Recent activity"), ("ctrl+t", "attention")):
        key(keys)
        window(title)
        check_names()
        key("Escape")
    # An invitation from Josh, answered by keys.
    theirs = josh.post("/api/folders", name="Songs")["id"]
    josh.post(f"/api/folders/{theirs}/share", username="carol", role="view")
    until("invitation said", lambda: spoken("Josh wants to share Songs with you."))
    until("invitation shown", lambda: has("Invitation: Josh wants to share Songs"))
    key("alt+u", "alt+d", "Home", "Return")
    until("the question", lambda: has("Yes, join"))
    key("alt+y")
    until("joined", lambda: has("Songs, from Josh, you can only look"))
    # Somebody signs up, and Carol lets them in.
    api.Client(address).post("/api/sign-up", name="Eve", username="eve",
                             email="eve@example.org", password=PASSWORD)
    until("sign up said", lambda: spoken("Eve wants an account."))
    until("sign up shown", lambda: has("Sign up: Eve wants an account."))
    key("alt+d", "Home", "Return")
    until("the question", lambda: has("User name eve, email address eve@example.org"))
    key("alt+y")
    until("let in", lambda: spoken("Eve has an account now."))
    assert api.Client(address).post("/api/sign-in", username="eve",
                                    password=PASSWORD)["token"]
    # Close the window, and open it again by starting the app again.
    key("alt+F4")
    until("closed", lambda: not any(o.getRoleName() == "frame" and o.getState(
        ).contains(pyatspi.STATE_SHOWING) for o in everything()))
    assert p.poll() is None
    second = app()
    second.wait(10)
    window("Family Sharing")
    key("ctrl+q")
    until("the end", lambda: p.poll() is not None)
    httpd.shutdown()


def signup():
    """Somebody new asks for an account in the app, by keys."""
    httpd = server.make_server("127.0.0.1", 0, W + "/srv", reserve=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{httpd.server_address[1]}"
    carol = api.Client(address)
    carol.token = carol.post("/api/join", username="carol", name="Carol",
                             code=open(httpd.store.setup_file).read(),
                             password=PASSWORD)["token"]
    p = app()
    window("Family Sharing")
    until("the welcome", lambda: has("Sign up: ask for an account"))
    key("Down", "Return")
    window("Sign up for Family Sharing")
    check_names()
    for words in (address, "eve@example.org", "Eve", "eve", PASSWORD):
        type_words(words)
        key("Tab")
    type_words(PASSWORD)
    key("Return")
    until("signed up", lambda: has("You signed up. The person who runs"))
    ask = carol.get("/api/folders")["signups"][0]
    assert (ask["name"], ask["email"]) == ("Eve", "eve@example.org")
    key("Return")
    until("the welcome again", lambda: has("Sign up: ask for an account"))
    carol.post("/api/admin/sign-up", id=ask["id"], yes=True)
    key("Return")
    window("Sign in to Family Sharing")
    key("Tab", "Tab")          # the address and the user name are there already
    type_words(PASSWORD)
    key("Return")
    until("the question about starting", lambda: has("Yes, start by itself"))
    key("alt+n")
    until("signed in", lambda: has("Welcome, Eve"))
    key("Return")
    until("her folder", lambda: has("My Files, only you can see it"))
    key("ctrl+q")
    until("the end", lambda: p.poll() is not None)
    httpd.shutdown()


try:
    {"first": first, "daily": daily, "signup": signup}[sys.argv[1]]()
finally:
    if sys.argv[1] == "first" and system.server_running():
        system.stop_server()            # also when the test failed
    wm.terminate()
if problems:
    print(json.dumps(sorted(set(problems)), indent=1))
    raise SystemExit("FAILED: some things have no name")
print("The window test passed:", sys.argv[1])
