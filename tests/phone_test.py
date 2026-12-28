"""Run by phone_test.sh, never by hand."""
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from playwright.sync_api import expect, sync_playwright  # noqa: E402
from honey_bun import api, server  # noqa: E402

W, ENGINE, PASSWORD = os.environ["W"], sys.argv[1], "purple horse battery"
httpd = server.make_server("127.0.0.1", 0, f"{W}/srv-{ENGINE}", reserve=0)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
address = f"http://127.0.0.1:{httpd.server_address[1]}"
expect.set_options(timeout=8000)


def join(username, name, code):
    c = api.Client(address)
    c.token = c.post("/api/join", code=code, username=username, name=name,
                     password=PASSWORD)["token"]
    return c


carol = join("carol", "Carol", open(httpd.store.setup_file).read())
josh = join("josh", "Josh", carol.post("/api/invites")["code"])
CHECK = """() => {
  const bad = [], seen = new Set();
  for (const e of document.querySelectorAll('[id]')) { if (seen.has(e.id)) bad.push('twice: ' + e.id); seen.add(e.id); }
  for (const e of document.querySelectorAll('main a, main button, main input, main select, nav a')) {
    if (!e.getClientRects().length) continue;
    const name = (e.labels && e.labels.length ? e.labels[0].textContent : e.textContent).trim();
    if (!name) bad.push('no name: ' + e.outerHTML.slice(0, 90));
    if (e.type !== 'checkbox' && e.getBoundingClientRect().height < 44) bad.push('small: ' + name);
  }
  if (document.querySelectorAll('h1').length !== 1) bad.push('headings');
  if (document.documentElement.scrollWidth > innerWidth) bad.push('wider than the screen: ' + document.documentElement.scrollWidth);
  const a = document.activeElement;
  if (a === document.body) bad.push('the focus is nowhere');
  return bad;
}"""


def main():
    with sync_playwright() as p:
        browser = (p.webkit.launch() if ENGINE == "webkit" else p.chromium.launch(
            executable_path=os.environ.get("CHROME", "/run/current-system/sw/bin/"
                                           "google-chrome")))
        ctx = browser.new_context(**{**p.devices["iPhone SE"], "accept_downloads": True})
        page = ctx.new_page()
        page.set_default_timeout(8000)
        faults = []
        page.on("pageerror", lambda e: faults.append(str(e)))
        page.on("console", lambda m: m.type == "error" and "status of 4" not in m.text
                and faults.append(m.text))
        page.on("dialog", lambda d: d.accept())

        def screen(title):
            expect(page.get_by_role("heading", level=1, name=title,
                                    exact=True)).to_be_focused()
            bad = page.evaluate(CHECK)
            assert not bad, (title, bad)
            print("ok:", title, flush=True)

        def said(words):
            expect(page.get_by_role("status")).to_contain_text(words)

        def press(name, role="button", exact=False):
            page.get_by_role(role, name=name, exact=exact).first.click()

        # Sign up, wait, be let in, sign in.
        page.goto(address + "/")
        press("Open Honey Bun in this browser", "link")
        screen("Sign in to Honey Bun")
        press("Sign up", "link")
        screen("Sign up for Honey Bun")
        page.get_by_label("Your name").fill("Eve <b>x</b>")
        page.get_by_label("Your email").fill("eve@example.org")
        page.get_by_label("Choose a user name").fill("eve")
        page.get_by_label("Choose a password").fill(PASSWORD)
        page.get_by_label("The password again").fill("other")
        press("Sign up")
        expect(page.get_by_role("alert")).to_be_focused()
        page.get_by_label("The password again").fill(PASSWORD)
        press("Sign up")
        screen("You signed up")
        ask = carol.get("/api/folders")["signups"][0]
        press("Sign in", "link")
        page.get_by_label("User name").fill("eve")
        page.get_by_label("Password").fill(PASSWORD)
        press("Sign in")
        expect(page.get_by_role("alert")).to_contain_text("not been answered yet")
        carol.post("/api/admin/sign-up", id=ask["id"], yes=True)
        press("Sign in")
        screen("Shared folders")
        expect(page.get_by_role("link", name="My Files, only you can see it")
               ).to_be_visible()
        # A new folder, files in it, a big one too.
        press("New shared folder", "link")
        screen("New shared folder")
        page.get_by_label("Name").fill("Trip")
        press("Make it")
        screen("Trip")
        said("Made the folder Trip.")
        fid = [f for f in carol.get("/api/people")["people"]] and httpd.store.one(
            "SELECT id FROM folders WHERE name='Trip'")[0]
        big = os.urandom(6_000_000)
        page.get_by_label("Add files from this phone").set_input_files([
            {"name": "å photo & <i>.txt".replace("<i>", "1"), "mimeType": "text/plain",
             "buffer": b"hello"},
            {"name": "big.bin", "mimeType": "application/octet-stream", "buffer": big}])
        said("Added 2 files.")
        photo = page.get_by_role("link", name="å photo & 1.txt, 5 bytes, from Eve <b>x")
        expect(photo).to_be_visible()
        assert page.evaluate(CHECK) in ([], ["the focus is nowhere"])
        photo.click()
        screen("å photo & 1.txt")
        opener = page.get_by_role("link", name="Open or save this file")
        assert opener.get_attribute("target") == "_blank"
        if ENGINE == "chrome":
            with page.expect_download() as d:
                page.evaluate("document.querySelector('a.main').removeAttribute('target')")
                opener.click()
            assert open(d.value.path(), "rb").read() == b"hello"
            assert d.value.suggested_filename == "å photo & 1.txt"
        press("Rename", "link")
        screen("Rename å photo & 1.txt")
        page.get_by_label("New name").fill("a?")
        press("Rename")
        expect(page.get_by_role("alert")).to_contain_text("Windows can't store it")
        page.get_by_label("New name").fill("beach.txt")
        press("Rename")
        screen("beach.txt")
        # A folder inside, and moving into it.
        press("Back to Trip", "link")
        screen("Trip")
        press("Make a folder here", "link")
        page.get_by_label("Name").fill("Old/x".replace("/x", ""))
        press("Make it")
        screen("Trip")
        press("beach.txt", "link")
        press("Move", "link", exact=True)
        screen("Move beach.txt")
        press("Move")
        screen("Old")
        press("beach.txt", "link")
        press("Delete", exact=True)
        screen("Old")
        said("Deleted beach.txt.")
        press("Deleted files", "link")
        screen("Deleted files in Trip")
        press("Bring back: Old/beach.txt")
        said("beach.txt is back.")
        # Replacing keeps the earlier version.
        press("Back to Trip", "link")
        screen("Trip")
        page.get_by_label("Add files from this phone").set_input_files(
            [{"name": "big.bin", "mimeType": "text/plain", "buffer": b"small"}])
        said("Added 1 file.")
        press("big.bin, 5 bytes", "link")
        screen("big.bin")
        press("Earlier versions", "link")
        screen("Earlier versions of big.bin")
        press("Bring back")
        screen("big.bin")
        expect(page.get_by_text("6 MB, from Eve")).to_be_visible()
        # Sharing: with somebody here, and by email.
        press("Back to Trip", "link")
        press("Share with somebody", "link")
        screen("Share Trip")
        page.get_by_label("Person").select_option("josh")
        press("Invite", exact=True)
        screen("People in Trip")
        expect(page.get_by_text("Josh, can look and change, has not answered")
               ).to_be_visible()
        press("Share with somebody", "link")
        page.get_by_label("Email address").fill("dana@example.org")
        press("Invite by email")
        screen("Almost done")
        letter = page.get_by_role("link", name="Open the email").get_attribute("href")
        assert letter.startswith("mailto:dana%40example.org?subject=Eve"), letter
        link = api.urlsplit(letter).query
        assert api.quote(address + "/i/", safe="") in link, letter
        press("Shared folders", "link")
        # Josh answers and adds something, while the list is read.
        screen("Shared folders")
        row = page.get_by_role("link", name="Trip, shared with Josh")
        row.focus()
        josh.post(f"/api/folders/{fid}/answer", yes=True)
        expect(page.get_by_role("link", name="Trip, shared with Josh, 2 files")
               ).to_be_focused()
        theirs = josh.post("/api/folders", name="Songs")["id"]
        josh.post(f"/api/folders/{theirs}/share", username="eve", role="view")
        said("Josh wants to share Songs with you.")
        expect(row).to_be_focused()
        press("Invitation: Josh wants", "link")
        screen("Invitation")
        press("Yes, join")
        screen("Shared folders")
        press("Songs, from Josh, you can only look", "link")
        screen("Songs")
        assert page.get_by_label("Add files from this phone").count() == 0
        note = f"{W}/{ENGINE}.txt"
        with open(note, "w") as f:
            f.write("la")
        josh.upload(theirs, "song.txt", note, 0)
        expect(page.get_by_role("link", name="song.txt, 2 bytes, from Josh")
               ).to_be_visible()
        for name in ("People in this folder", "Recent activity", "Deleted files"):
            press(name, "link")
            expect(page.get_by_role("heading", level=1)).to_contain_text("in Songs")
            assert not page.evaluate(CHECK), name
            press("Back to Songs", "link")
            screen("Songs")
        press("Leave the shared folder")
        screen("Shared folders")
        said("You left Songs.")
        # The big letters and the dark colours of the phone.
        page.emulate_media(color_scheme="dark")
        page.evaluate("document.documentElement.style.fontSize = '40px'")
        assert not page.evaluate(CHECK), page.evaluate(CHECK)
        page.evaluate("document.documentElement.style.fontSize = ''")
        # Coming back later, a new password, signing out.
        page.reload()
        screen("Shared folders")
        press("Account", "link")
        screen("Account")
        assert page.get_by_role("link", name="Invite somebody").count() == 0
        press("Change my password", "link")
        screen("Change my password")
        page.get_by_label("Your password now").fill(PASSWORD)
        page.get_by_label("A new password").fill("another good one")
        page.get_by_label("The new password again").fill("another good one")
        press("Change it")
        screen("Account")
        press("Sign out")
        screen("Sign in to Honey Bun")
        assert page.evaluate("localStorage.length") == 0
        # Carol, the administrator, answers a sign up on the phone.
        api.Client(address).post("/api/sign-up", name="Zoe", username="zoe",
                                 email="z@example.org", password=PASSWORD)
        page.get_by_label("User name").fill("carol")
        page.get_by_label("Password").fill(PASSWORD)
        press("Sign in")
        screen("Shared folders")
        press("Sign up: Zoe wants an account", "link")
        screen("Sign up")
        press("Yes, let them in")
        said("Zoe has an account now.")
        assert not faults, faults
        if os.environ.get("PICTURES"):
            page.screenshot(path=f"{os.environ['PICTURES']}/phone-{ENGINE}.png")
        browser.close()
    print("The phone test passed:", ENGINE)


main()
