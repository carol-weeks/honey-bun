#!/usr/bin/env python3
"""Tests of the Honey Bun server and the syncing, with pretend people, a real
server on this computer only, and private folders.

Honey Bun. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
"""
import email
import email.policy
import hashlib
import http.client
import os
import re
import shutil
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from honey_bun import api, names, server, sync  # noqa: E402

PASSWORD = "purple horse battery"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="honey-bun-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.httpd = server.make_server("127.0.0.1", 0, os.path.join(self.tmp, "srv"),
                                        space=5_000_000, reserve=0,
                                        max_file=4_000_000)
        self.store = self.httpd.store
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.store.close)
        self.addCleanup(self.httpd.shutdown)
        self.address = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        code = open(self.store.setup_file).read()
        self.carol = self.join("carol", "Carol", code)
        self.josh = self.join("josh", "Josh")
        self.dana = self.join("dana", "Dana")

    def join(self, username, name, code=None):
        code = code or self.carol.post("/api/invites")["code"]
        c = api.Client(self.address)
        c.token = c.post("/api/join", code=code, username=username, name=name,
                         password=PASSWORD)["token"]
        return c

    def refused(self, status, fn, *a, **k):
        with self.assertRaises(api.Refused) as e:
            fn(*a, **k)
        self.assertEqual(e.exception.status, status, str(e.exception))
        return e.exception

    def shared(self, role="edit", name="Family"):
        fid = self.carol.post("/api/folders", name=name)["id"]
        self.carol.post(f"/api/folders/{fid}/share", username="josh", role=role)
        self.josh.post(f"/api/folders/{fid}/answer", yes=True)
        return fid

    def put(self, client, fid, path, data, base=0):
        return client.request("PUT", f"/api/folders/{fid}/file?path="
                              f"{api.quote(path)}&base={base}&mtime=1000", data,
                              {"X-Sha256": sha(data)})["rev"]

    def read(self, client, fid, path):
        with tempfile.TemporaryFile() as f:
            client.download(fid, path, f)
            f.seek(0)
            return f.read()

    def files(self, client, fid):
        return {r["path"]: r for r in client.get(f"/api/folders/{fid}/files")["files"]}


class ServerTests(Base):
    def test_only_with_an_invite(self):
        self.assertFalse(os.path.exists(self.store.setup_file))
        c = api.Client(self.address)
        self.refused(403, c.post, "/api/join", code="nope", username="eve",
                     name="Eve", password=PASSWORD)
        code = self.carol.post("/api/invites")["code"]
        self.join("eve", "Eve", code.upper().replace("-", " "))
        self.refused(403, c.post, "/api/join", code=code, username="eve2",
                     name="Eve", password=PASSWORD)       # a code works once
        self.refused(403, self.josh.post, "/api/invites")
        for path in ("/api/me", "/api/people", "/api/folders", "/api/wait",
                     "/api/folders/1/files", "/api/folders/1/file?path=a"):
            self.refused(401, c.get, path)

    def test_every_address_needs_signing_in(self):
        self.assertEqual({p.pattern for _, p, _, signed_in in server.ROUTES
                          if not signed_in},
                         {"/api/hello", "/api/join", "/api/sign-in",
                          "/api/sign-up", "/signup", "/",
                          "/app", "/app/([a-z.]*)", "/d/([A-Za-z0-9_-]{32})",
                          "/i/" + server.LINK, "/e/" + server.LINK})

    def test_sign_in(self):
        c = api.Client(self.address)
        c.token = c.post("/api/sign-in", username="Josh", password=PASSWORD)["token"]
        self.assertEqual(c.get("/api/me")["name"], "Josh")
        c.post("/api/sign-out")
        self.refused(401, c.get, "/api/me")
        for _ in range(8):
            self.refused(403, c.post, "/api/sign-in", username="josh",
                         password="wrong password")
        self.refused(429, c.post, "/api/sign-in", username="josh", password=PASSWORD)

    def test_change_password_signs_out_the_others(self):
        other = api.Client(self.address)
        other.token = other.post("/api/sign-in", username="josh",
                                 password=PASSWORD)["token"]
        self.refused(403, self.josh.post, "/api/me/password", old="no",
                     password="another good one")
        self.josh.token = self.josh.post("/api/me/password", old=PASSWORD,
                                         password="another good one")["token"]
        self.josh.get("/api/me")
        self.refused(401, other.get, "/api/me")

    def test_strangers_see_nothing(self):
        fid = self.shared()
        self.put(self.carol, fid, "secret.txt", b"x")
        for fn in (lambda: self.dana.get(f"/api/folders/{fid}/files"),
                   lambda: self.read(self.dana, fid, "secret.txt"),
                   lambda: self.put(self.dana, fid, "new.txt", b"y"),
                   lambda: self.dana.get(f"/api/folders/{fid}/activity"),
                   lambda: self.dana.get(f"/api/folders/{fid}/deleted"),
                   lambda: self.dana.get(f"/api/folders/{fid}/versions", path="a"),
                   lambda: self.dana.post(f"/api/folders/{fid}/copy", path="a",
                                          sha256=sha(b"x")),
                   lambda: self.dana.post(f"/api/folders/{fid}/move",
                                          path="secret.txt", to="b"),
                   lambda: self.dana.post(f"/api/folders/{fid}/restore", id=1),
                   lambda: self.dana.post(f"/api/folders/{fid}/share",
                                          username="dana", role="edit"),
                   lambda: self.dana.delete(f"/api/folders/{fid}")):
            self.assertEqual(self.refused(404, fn).code, "no-folder")
        # A file in one folder can't be taken into another by its number.
        mine = self.dana.get("/api/folders")["folders"][0]["id"]
        self.refused(404, self.dana.post, f"/api/folders/{mine}/copy", path="a",
                     sha256=sha(b"x"))

    def test_invited_but_not_joined_sees_no_files(self):
        fid = self.shared()
        self.carol.post(f"/api/folders/{fid}/share", username="dana", role="view")
        self.refused(404, self.dana.get, f"/api/folders/{fid}/files")
        invitation = self.dana.get("/api/folders")["invitations"][0]
        self.assertEqual((invitation["name"], invitation["from"]["name"]),
                         ("Family", "Carol"))
        self.dana.post(f"/api/folders/{fid}/answer", yes=False)
        self.assertEqual(self.dana.get("/api/folders")["invitations"], [])
        self.refused(404, self.dana.post, f"/api/folders/{fid}/answer", yes=True)

    def test_look_only(self):
        fid = self.shared("view")
        rev = self.put(self.carol, fid, "a.txt", b"one")
        self.assertEqual(self.read(self.josh, fid, "a.txt"), b"one")
        for fn in (lambda: self.put(self.josh, fid, "a.txt", b"two", rev),
                   lambda: self.josh.post(f"/api/folders/{fid}/delete", path="a.txt"),
                   lambda: self.josh.post(f"/api/folders/{fid}/make-dir", path="d"),
                   lambda: self.josh.post(f"/api/folders/{fid}/copy", path="b",
                                          sha256=sha(b"one")),
                   lambda: self.josh.post(f"/api/folders/{fid}/restore", id=1),
                   lambda: self.josh.post(f"/api/folders/{fid}/rename", name="x"),
                   lambda: self.josh.post(f"/api/folders/{fid}/move", path="a.txt",
                                          to="b")):
            self.refused(403, fn)
        self.carol.post(f"/api/folders/{fid}/share", username="josh", role="edit")
        self.put(self.josh, fid, "a.txt", b"two", rev)

    def test_taken_out_and_leaving(self):
        fid = self.shared()
        self.refused(403, self.josh.post, f"/api/folders/{fid}/remove-person",
                     username="carol")
        self.refused(400, self.carol.post, f"/api/folders/{fid}/remove-person",
                     username="carol")
        self.carol.post(f"/api/folders/{fid}/remove-person", username="josh")
        self.refused(404, self.josh.get, f"/api/folders/{fid}/files")

    def test_names_stay_inside(self):
        fid = self.shared()
        for bad in ("../x", "/etc/x", "a/../../x", "a//b", "..", "", "a\\..\\b", "C:x",
                    "a\0b", "con.txt", "end.", " x", "x/ y", "a?", "x\ny"):
            self.refused(400, self.put, self.carol, fid, bad, b"z")
            self.refused(400, self.carol.post, f"/api/folders/{fid}/make-dir", path=bad)
        self.refused(400, self.carol.post, "/api/folders", name="../up")

    def test_nobody_is_overwritten(self):
        fid = self.shared()
        rev = self.put(self.carol, fid, "a.txt", b"one")
        self.put(self.josh, fid, "a.txt", b"two", rev)
        self.refused(409, self.put, self.carol, fid, "a.txt", b"three", rev)
        self.refused(409, self.put, self.carol, fid, "A.TXT", b"three")
        self.refused(409, self.carol.post, f"/api/folders/{fid}/delete", path="a.txt",
                     base=rev)
        self.assertEqual(self.read(self.carol, fid, "a.txt"), b"two")

    def test_versions_and_deleted(self):
        fid = self.shared()
        rev = self.put(self.carol, fid, "d/a.txt", b"one")
        self.put(self.josh, fid, "d/a.txt", b"two", rev)
        old = self.josh.get(f"/api/folders/{fid}/versions", path="d/a.txt")["files"]
        self.assertEqual([(v["by"], v["gone_by"]) for v in old], [("Carol", "Josh")])
        self.josh.post(f"/api/folders/{fid}/restore", id=old[0]["id"])
        self.assertEqual(self.read(self.carol, fid, "d/a.txt"), b"one")
        self.josh.post(f"/api/folders/{fid}/delete", path="d")
        self.assertEqual(self.files(self.carol, fid), {})
        gone = self.carol.get(f"/api/folders/{fid}/deleted")["files"]
        self.assertEqual([g["path"] for g in gone], ["d/a.txt"])
        self.put(self.carol, fid, "d/a.txt", b"new")
        back = self.carol.post(f"/api/folders/{fid}/restore", id=gone[0]["id"])
        self.assertEqual(back["path"], "d/a (restored).txt")
        self.assertEqual(self.read(self.carol, fid, back["path"]), b"one")

    def test_move(self):
        fid = self.shared()
        self.put(self.carol, fid, "old/in/a.txt", b"one")
        self.refused(400, self.carol.post, f"/api/folders/{fid}/move", path="old",
                     to="old/in/x")
        self.carol.post(f"/api/folders/{fid}/move", path="old", to="New")
        self.assertEqual(set(self.files(self.carol, fid)),
                         {"New", "New/in", "New/in/a.txt"})
        self.carol.post(f"/api/folders/{fid}/move", path="New", to="new")
        self.assertIn("new/in/a.txt", self.files(self.carol, fid))
        self.put(self.carol, fid, "b.txt", b"b")
        self.refused(409, self.carol.post, f"/api/folders/{fid}/move", path="b.txt",
                     to="new")

    def test_space(self):
        fid = self.shared()
        self.put(self.josh, fid, "big", b"x" * 3_000_000)
        e = self.refused(507, self.put, self.josh, fid, "big2", b"y" * 3_000_000)
        self.assertIn("Carol", str(e))
        self.refused(507, self.josh.get, f"/api/folders/{fid}/room", path="b", base=0,
                     size=3_000_000)
        self.refused(413, self.josh.get, f"/api/folders/{fid}/room", path="b", base=0,
                     size=9_000_000)

    def test_damaged_upload_is_not_kept(self):
        fid = self.shared()
        self.refused(422, self.josh.request, "PUT",
                     f"/api/folders/{fid}/file?path=a&base=0", b"abc",
                     {"X-Sha256": sha(b"abd")})
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1])
        conn.request("PUT", f"/api/folders/{fid}/file?path=a&base=0", b"abc", {
            "X-Sha256": sha(b"abc"), "Content-Length": "9",
            "Authorization": "Bearer " + self.josh.token})
        conn.close()                    # cut off in the middle
        time.sleep(0.3)
        self.assertEqual(self.files(self.josh, fid), {})
        self.assertEqual(os.listdir(self.store.incoming), [])

    def test_clean(self):
        fid = self.shared()
        self.put(self.carol, fid, "a", b"one")
        self.put(self.carol, fid, "b", b"two")
        self.carol.post(f"/api/folders/{fid}/delete", path="a")
        self.store.clean()
        self.assertTrue(os.path.exists(self.store.blob(sha(b"one"))))
        with self.store.change():
            self.store.db.execute("UPDATE versions SET gone_at=gone_at-31*86400")
        self.store.clean()
        self.assertFalse(os.path.exists(self.store.blob(sha(b"one"))))
        self.assertEqual(self.read(self.josh, fid, "b"), b"two")

    def test_link_for_one_file(self):
        fid = self.shared()
        self.put(self.carol, fid, "a b.txt", b"one")
        self.refused(404, self.dana.post, f"/api/folders/{fid}/ticket", path="a b.txt")
        code = self.josh.post(f"/api/folders/{fid}/ticket", path="a b.txt")["ticket"]

        def fetch():
            conn = http.client.HTTPConnection("127.0.0.1",
                                              self.httpd.server_address[1])
            conn.request("GET", "/d/" + code)
            r = conn.getresponse()
            out = r.status, r.read(), r.headers["Content-Disposition"]
            conn.close()
            return out
        self.assertEqual(fetch(), (200, b"one", "attachment; filename*=UTF-8''a%20b.txt"))
        self.carol.post(f"/api/folders/{fid}/remove-person", username="josh")
        self.assertEqual(fetch()[0], 404)
        self.carol.post(f"/api/folders/{fid}/share", username="josh", role="edit")
        self.josh.post(f"/api/folders/{fid}/answer", yes=True)
        self.assertEqual(fetch()[0], 200)
        uid, f, path, _ = self.store.tickets[code]
        self.store.tickets[code] = (uid, f, path, time.time() - 1)
        self.assertEqual(fetch()[0], 404)

    def test_administrators(self):
        self.refused(403, self.josh.post, "/api/admin/person", username="carol",
                     action="remove")
        self.refused(409, self.carol.post, "/api/admin/person", username="carol",
                     action="not-admin")
        new = self.carol.post("/api/admin/person", username="josh",
                              action="new-password")["password"]
        self.refused(401, self.josh.get, "/api/me")
        self.josh.token = self.josh.post("/api/sign-in", username="josh",
                                         password=new)["token"]
        self.carol.post("/api/admin/person", username="josh", action="admin")
        self.josh.post("/api/invites")
        fid = self.shared()
        self.carol.post("/api/admin/person", username="dana", action="remove")
        self.refused(401, self.dana.get, "/api/me")
        self.carol.post("/api/me/delete", old=PASSWORD)
        self.refused(404, self.josh.get, f"/api/folders/{fid}/files")

    def test_wait_answers_at_once(self):
        fid = self.shared()
        mark = self.josh.get("/api/wait")["mark"]
        got = []
        t = threading.Thread(target=lambda: got.append(
            self.josh.get("/api/wait", mark=mark)["mark"]))
        t.start()
        time.sleep(0.2)
        self.assertEqual(got, [])
        self.put(self.carol, fid, "a", b"1")
        t.join(5)
        self.assertTrue(got and got[0] != mark)

    def test_private_on_disk(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.store.folder).st_mode), 0o700)
        raw = open(os.path.join(self.store.folder, "honey-bun.db"), "rb").read()
        wal = os.path.join(self.store.folder, "honey-bun.db-wal")
        raw += open(wal, "rb").read() if os.path.exists(wal) else b""
        self.assertNotIn(self.carol.token.encode(), raw)
        self.assertNotIn(PASSWORD.encode(), raw)


class PostOffice:
    """A pretend mail server that keeps the letters."""

    def __init__(self):
        self.letters, self.broken = [], False
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            with c, c.makefile("rwb") as f:
                def say(words):
                    f.write(words + b"\r\n")
                    f.flush()
                say(b"220 hello")
                while line := f.readline():
                    word = line[:4].upper()
                    if word == b"DATA":
                        say(b"354 go")
                        raw = b""
                        while (line := f.readline()) != b".\r\n":
                            raw += line
                        self.letters.append(email.message_from_bytes(
                            raw, policy=email.policy.default))
                        say(b"250 ok")
                    elif word == b"QUIT":
                        say(b"221 bye")
                        break
                    else:
                        say(b"550 no" if self.broken and word == b"RCPT" else b"250 ok")


class MailTests(Base):
    def setUp(self):
        super().setUp()
        self.post = PostOffice()
        self.addCleanup(self.post.sock.close)

    def connect_mail(self, **more):
        self.carol.post("/api/admin/settings", **{
            "host": "127.0.0.1", "port": self.post.port, "user": "", "password": "",
            "sender": "share@example.org", "public": self.address,
            "members_invite": True, **more})
        self.post.letters.clear()

    def link(self):
        words = self.post.letters[-1].get_body(("plain",)).get_content()
        return re.search(r"http\S+/[ie]/\S+", words)[0]

    def web(self, link, **form):
        """(status, page), as a browser would."""
        u = api.urlsplit(link)
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=20)
        if form:
            conn.request("POST", u.path, api.urlencode(form), {
                "Content-Type": "application/x-www-form-urlencoded"})
        else:
            conn.request("GET", u.path)
        r = conn.getresponse()
        out = r.status, r.read().decode()
        self.assertIn("frame-ancestors 'none'", r.headers["Content-Security-Policy"])
        conn.close()
        return out

    def folder(self, client=None):
        return (client or self.carol).post("/api/folders", name="Fotos & more")["id"]

    def invite(self, fid, to, role="edit", client=None):
        return (client or self.carol).post("/api/email-invites", email=to, folder=fid,
                                           role=role)

    def test_somebody_new_accepts_from_the_email(self):
        self.connect_mail()
        fid = self.folder(self.josh)
        self.assertEqual(self.invite(fid, "Eve@Example.org", "view", self.josh)["sent"],
                         True)
        letter = self.post.letters[-1]
        self.assertEqual(letter["To"], "eve@example.org")
        self.assertEqual(letter["Subject"],
                         "Josh wants to share the folder Fotos & more with you")
        self.assertIn(self.link(), letter.get_body(("html",)).get_content())
        for _ in range(3):              # a mail program looks at the link by itself
            status, page = self.web(self.link())
            self.assertEqual(status, 200)
        self.assertIn("Fotos &amp; more", page)
        self.assertEqual(len(self.carol.get("/api/people")["people"]), 3)
        form = dict(do="join", name="Eve", username="eve", password=PASSWORD)
        status, page = self.web(self.link(), **form, again="something else")
        self.assertEqual(status, 400)
        self.assertIn("not the same", page)
        status, page = self.web(self.link(), **form, again=PASSWORD)
        self.assertEqual(status, 200, page)
        self.assertIn("You accepted", page)
        eve = api.Client(self.address)
        eve.token = eve.post("/api/sign-in", username="eve", password=PASSWORD)["token"]
        f = [f for f in eve.get("/api/folders")["folders"] if f["id"] == fid][0]
        self.assertEqual(f["role"], "view")
        self.assertEqual(eve.get("/api/me")["email"], "eve@example.org")
        self.assertEqual(self.web(self.link())[0], 404)          # only once
        # Next time one press is enough, because the address is known.
        other = self.folder()
        self.invite(other, "eve@example.org")
        self.assertIn("Accept as Eve", self.web(self.link())[1])
        self.assertEqual(self.web(self.link(), do="accept")[0], 200)
        self.assertEqual(self.files(eve, other), {})
        self.refused(409, self.invite, other, "eve@example.org")

    def test_somebody_with_an_account(self):
        self.connect_mail()
        fid = self.folder()
        self.invite(fid, "j@example.org")
        self.assertEqual(self.web(self.link(), do="accept")[0], 400)
        self.assertEqual(self.web(self.link(), do="sign-in", username="josh",
                                  password="wrong one here")[0], 403)
        self.refused(404, self.josh.get, f"/api/folders/{fid}/files")
        self.assertEqual(self.web(self.link(), do="sign-in", username="josh",
                                  password=PASSWORD)[0], 200)
        self.assertEqual(self.files(self.josh, fid), {})

    def test_no_and_taking_back(self):
        self.connect_mail()
        fid = self.folder()
        self.invite(fid, "a@example.org")
        first = self.link()
        self.assertEqual(self.carol.get("/api/folders")["folders"][0]["emails"],
                         [{"email": "a@example.org", "role": "edit"}])
        self.invite(fid, "a@example.org", "view")
        self.assertEqual(self.web(first)[0], 404)        # the newer one counts
        self.assertEqual(self.web(self.link(), do="no")[0], 200)
        self.assertEqual(self.web(self.link())[0], 404)
        self.invite(fid, "a@example.org")
        self.refused(404, self.josh.post, f"/api/folders/{fid}/cancel-email",
                     email="a@example.org")
        self.carol.post(f"/api/folders/{fid}/cancel-email", email="a@example.org")
        self.assertEqual(self.web(self.link())[0], 404)
        self.invite(fid, "a@example.org")
        self.carol.delete(f"/api/folders/{fid}")
        self.assertEqual(self.web(self.link())[0], 404)

    def test_from_your_own_mail_program(self):
        """No mail server: the code goes to the app. It proves nothing about
        who owns the address, so it never ties the address to an account."""
        fid = self.folder(self.josh)
        code = self.invite(fid, "carol@example.org", client=self.josh)
        self.assertFalse(code["sent"])
        eve = self.join("eve", "Eve", code["code"])
        self.assertEqual(self.files(eve, fid), {})
        self.assertEqual(eve.get("/api/me")["email"], "")

    def test_who_may_invite(self):
        fid = self.shared()
        self.refused(403, self.invite, fid, "x@example.org", client=self.josh)
        self.refused(404, self.invite, fid, "x@example.org", client=self.dana)
        self.refused(403, self.josh.post, "/api/email-invites", email="x@example.org")
        for path in ("get", "post"):
            self.refused(403, getattr(self.josh, path), "/api/admin/settings")
        self.connect_mail(members_invite=False)
        mine = self.folder(self.josh)
        self.invite(mine, "x@example.org", client=self.josh)
        self.assertNotIn("make my account", self.web(self.link())[1])
        self.assertEqual(self.web(self.link(), do="join", name="X", username="xxx",
                                  password=PASSWORD, again=PASSWORD)[0], 403)
        self.assertEqual(self.web(self.link(), do="sign-in", username="dana",
                                  password=PASSWORD)[0], 200)

    def test_bad_addresses_and_mail_trouble(self):
        self.connect_mail()
        fid = self.folder()
        for bad in ("", "x", "a@b", "a@example.org\nBcc: b@example.org", "a b@example.org",
                    "a@example.org,b@example.org"):
            self.refused(400, self.invite, fid, bad)
        self.post.broken = True
        self.refused(502, self.invite, fid, "a@example.org")
        self.assertEqual(self.carol.get("/api/folders")["folders"][0]["emails"], [])
        self.post.broken = False
        for _ in range(40):
            try:
                self.invite(fid, "a@example.org")
            except api.Refused as e:
                self.assertEqual(e.status, 429)
                break
        else:
            self.fail("There is no end to the letters")

    def test_my_address_and_sharing_in_the_app(self):
        self.refused(409, self.josh.post, "/api/me/email", email="j@example.org")
        self.connect_mail()
        self.josh.post("/api/me/email", email="j@example.org")
        self.web(self.link())
        self.assertEqual(self.josh.get("/api/me")["email"], "")
        self.assertEqual(self.web(self.link(), ok="1")[0], 200)
        self.assertEqual(self.josh.get("/api/me")["email"], "j@example.org")
        fid = self.folder()
        self.assertTrue(self.carol.post(f"/api/folders/{fid}/share", username="josh",
                                        role="edit")["sent"])
        self.assertEqual(self.web(self.link(), do="accept")[0], 200)
        self.assertEqual(self.files(self.josh, fid), {})
        self.assertEqual(self.josh.get("/api/folders")["invitations"], [])

    def test_sign_up(self):
        c = api.Client(self.address)
        self.assertIn("Sign up", self.web(self.address + "/")[1])
        self.assertIn("Choose a password", self.web(self.address + "/signup")[1])
        form = dict(name="Eve <b>", username="Eve", email="eve@example.org",
                    password=PASSWORD)
        status, page = self.web(self.address + "/signup", **form, again="other")
        self.assertEqual(status, 400)
        self.assertIn("Eve &lt;b&gt;", page)
        self.assertNotIn(PASSWORD, page)
        mark = self.carol.get("/api/wait")["mark"]
        self.assertEqual(self.web(self.address + "/signup", **form, again=PASSWORD)[0],
                         200)
        self.assertNotEqual(self.carol.get("/api/wait", mark=mark)["mark"], mark)
        # Not in before the answer, and only a right password hears that it waits.
        e = self.refused(403, c.post, "/api/sign-in", username="eve", password=PASSWORD)
        self.assertEqual(e.code, "waiting")
        e = self.refused(403, c.post, "/api/sign-in", username="eve", password="wrong")
        self.assertEqual(e.code, "")
        self.assertEqual(len(self.carol.get("/api/people")["people"]), 3)
        self.refused(409, c.post, "/api/sign-up", **dict(form, username="josh"))
        self.refused(409, c.post, "/api/sign-up", **form)
        self.assertEqual(self.josh.get("/api/folders")["signups"], [])
        ask = self.carol.get("/api/folders")["signups"][0]
        self.assertNotIn("pw_hash", ask)
        self.refused(403, self.josh.post, "/api/admin/sign-up", id=ask["id"], yes=True)
        self.connect_mail()
        self.assertTrue(self.carol.post("/api/admin/sign-up", id=ask["id"],
                                        yes=True)["sent"])
        self.assertIn("User name: eve",
                      self.post.letters[-1].get_body(("plain",)).get_content())
        c.token = c.post("/api/sign-in", username="eve", password=PASSWORD)["token"]
        self.assertEqual(c.get("/api/me")["email"], "")   # nobody checked it
        self.assertFalse(c.get("/api/me")["admin"])
        self.refused(404, self.carol.post, "/api/admin/sign-up", id=ask["id"], yes=True)

    def test_sign_up_no_off_and_limits(self):
        c, form = api.Client(self.address), dict(name="X", email="x@example.org",
                                                 password=PASSWORD)
        c.post("/api/sign-up", username="xxx", **form)
        ask = self.carol.get("/api/folders")["signups"][0]
        self.carol.post("/api/admin/sign-up", id=ask["id"], yes=False)
        e = self.refused(403, c.post, "/api/sign-in", username="xxx", password=PASSWORD)
        self.assertEqual(e.code, "")
        for n in range(4):
            c.post("/api/sign-up", username=f"xxx{n}", **form)
        self.refused(429, c.post, "/api/sign-up", username="xxx9", **form)
        self.store.tries.clear()
        self.carol.post("/api/admin/settings", host="", members_invite=True,
                        sign_up=False)
        self.refused(403, c.post, "/api/sign-up", username="xxx9", **form)

    def test_the_mail_password_stays_on_the_server(self):
        self.connect_mail()
        data = self.store.settings()
        self.store.save_settings(dict(data, password="secret!"))
        self.assertIs(self.carol.get("/api/admin/settings")["password"], True)
        path = os.path.join(self.store.folder, "settings.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)


class AddressTests(unittest.TestCase):
    def test_addresses(self):
        for given, want in (("share.example.org", "https://share.example.org"),
                            ("192.168.1.5:8490", "http://192.168.1.5:8490"),
                            ("localhost:8490/", "http://localhost:8490"),
                            ("https://a.example/share", "https://a.example/share")):
            self.assertEqual(api.tidy_address(given), want)
        for bad in ("", "http://share.example.org", "http://8.8.8.8", "ftp://x",
                    "https://me:pw@example.org", "http://localhost:x"):
            self.assertRaises(ValueError, api.tidy_address, bad)


class SyncTests(Base):
    def setUp(self):
        super().setUp()
        old = sync.SETTLE
        sync.SETTLE = 0
        self.addCleanup(setattr, sync, "SETTLE", old)
        self.news = {}
        self.a = self.computer(self.carol, "Carol")
        self.b = self.computer(self.josh, "Josh")

    def computer(self, client, name, tag=""):
        news = self.news.setdefault(name + tag, [])
        s = sync.Sync(client, os.path.join(self.tmp, name + tag, "Honey Bun"),
                      os.path.join(self.tmp, name + tag, "data"), name,
                      on_news=news.extend)
        self.addCleanup(s.stop)
        return s

    def go(self, *computers, tidy=True):
        for _ in range(12):
            if all([c.round() for c in computers or (self.a, self.b)]):
                if tidy:
                    for c in computers or (self.a, self.b):
                        self.assertEqual(c.problems, [])
                return
        self.fail("It never got finished: " + repr(
            [c.problems for c in computers or (self.a, self.b)]))

    def write(self, comp, path, data):
        full = os.path.join(comp.root, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)
        return full

    def tree(self, comp, folder="Family"):
        out, base = {}, os.path.join(comp.root, folder)
        for d, dirs, files in os.walk(base):
            rel = os.path.relpath(d, base).replace(os.sep, "/")
            start = "" if rel == "." else rel + "/"
            for n in dirs:
                out[start + n] = None
            for n in files:
                if n != names.MARKER:
                    with open(os.path.join(d, n), "rb") as f:
                        out[start + n] = f.read()
        return out

    def same(self, want=None):
        self.assertEqual(self.tree(self.a), self.tree(self.b))
        if want is not None:
            self.assertEqual(self.tree(self.a), want)

    def test_there_and_back(self):
        self.shared()
        self.go()
        self.assertTrue(os.path.isdir(os.path.join(self.a.root, "My Files")))
        self.write(self.a, "Family/Fotos/å dog.txt", b"woof")
        os.makedirs(os.path.join(self.a.root, "Family", "empty"))
        self.go()
        self.same({"Fotos": None, "Fotos/å dog.txt": b"woof", "empty": None})
        self.assertIn("Carol added Fotos/å dog.txt, in Family.", self.news["Josh"])
        self.assertEqual([n for n in self.news["Carol"] if "added" in n], [])
        self.write(self.b, "Family/Fotos/å dog.txt", b"bark bark")
        self.go()
        self.same({"Fotos": None, "Fotos/å dog.txt": b"bark bark", "empty": None})
        shutil.rmtree(os.path.join(self.b.root, "Family", "Fotos"))
        self.go()
        self.same({"empty": None})
        kept = [f for _, _, fs in os.walk(self.a.kept) for f in fs]
        self.assertEqual(kept, ["å dog.txt"])

    def test_both_changed(self):
        self.shared()
        self.write(self.a, "Family/a.txt", b"start")
        self.go()
        self.write(self.a, "Family/a.txt", b"from carol")
        self.write(self.b, "Family/a.txt", b"from josh!")
        self.go()
        self.same()
        self.assertEqual(sorted(self.tree(self.a).values()),
                         [b"from carol", b"from josh!"])
        self.assertTrue(any("Both are kept" in n for n in
                            self.news["Carol"] + self.news["Josh"]))

    def test_same_new_file_twice(self):
        self.shared()
        self.go()
        self.write(self.a, "Family/x.txt", b"same")
        self.write(self.b, "Family/x.txt", b"same")
        self.go()
        self.same({"x.txt": b"same"})

    def test_deleted_here_changed_there(self):
        self.shared()
        self.write(self.a, "Family/a.txt", b"one")
        self.go()
        for gone, changed in ((self.a, self.b), (self.b, self.a)):
            os.unlink(os.path.join(gone.root, "Family", "a.txt"))
            text = b"new words" + str(time.time()).encode()
            self.write(changed, "Family/a.txt", text)
            self.go()
            self.same({"a.txt": text})        # the change wins over the deletion

    def test_moved_file_is_not_sent_again(self):
        self.shared()
        self.write(self.a, "Family/a.bin", b"q" * 100000)
        self.go()
        sent = []
        real_up, real_down = api.Client.upload, api.Client.download
        api.Client.upload = lambda *a: sent.append(a) or real_up(*a)
        api.Client.download = lambda *a: sent.append(a) or real_down(*a)
        try:
            os.makedirs(os.path.join(self.a.root, "Family", "sub"))
            os.rename(os.path.join(self.a.root, "Family", "a.bin"),
                      os.path.join(self.a.root, "Family", "sub", "b.bin"))
            self.go()
        finally:
            api.Client.upload, api.Client.download = real_up, real_down
        self.same({"sub": None, "sub/b.bin": b"q" * 100000})
        self.assertEqual(sent, [])

    def test_only_capitals_changed(self):
        self.shared()
        self.write(self.a, "Family/a.txt", b"one")
        self.go()
        os.rename(os.path.join(self.a.root, "Family", "a.txt"),
                  os.path.join(self.a.root, "Family", "A.txt"))
        self.go()
        self.same({"A.txt": b"one"})

    def test_file_becomes_folder(self):
        self.shared()
        self.write(self.a, "Family/x", b"one")
        self.go()
        os.unlink(os.path.join(self.a.root, "Family", "x"))
        self.write(self.a, "Family/x/y.txt", b"two")
        self.go()
        self.assertEqual(self.tree(self.a)["x/y.txt"], b"two")
        self.assertEqual(self.tree(self.b)["x/y.txt"], b"two")

    def test_many_deleted_asks_first(self):
        self.shared()
        for i in range(20):
            self.write(self.a, f"Family/{i}.txt", str(i).encode())
        self.go()
        fid = list(self.a.overview["folders"])[0]["id"]
        for i in range(18):
            os.unlink(os.path.join(self.a.root, "Family", f"{i}.txt"))
        self.a.round()
        self.go(self.b)
        self.assertEqual(self.a.asking, {fid: ("Family", 18)})
        self.assertEqual(len(self.tree(self.b)), 20)
        self.a.answer(fid, delete=False)
        self.go()
        self.assertEqual(len(self.tree(self.a)), 20)
        for i in range(18):
            os.unlink(os.path.join(self.a.root, "Family", f"{i}.txt"))
        self.a.round()
        self.a.answer(fid, delete=True)
        self.go()
        self.assertEqual(len(self.tree(self.b)), 2)

    def test_missing_folder_is_not_a_deletion(self):
        self.shared()
        self.write(self.a, "Family/a.txt", b"one")
        self.go()
        shutil.rmtree(self.a.root)
        os.makedirs(self.a.root)
        self.go()
        self.same({"a.txt": b"one"})

    def test_look_only(self):
        self.shared("view")
        self.write(self.a, "Family/a.txt", b"one")
        self.go()
        self.write(self.b, "Family/a.txt", b"josh was here")
        self.write(self.b, "Family/new.txt", b"josh")
        self.go(tidy=False)
        self.assertEqual(len(self.b.problems), 2)
        self.assertEqual(self.tree(self.a), {"a.txt": b"one"})
        self.write(self.a, "Family/a.txt", b"carol again")
        os.unlink(os.path.join(self.b.root, "Family", "new.txt"))
        self.go(tidy=False)
        self.go()
        self.same({"a.txt": b"carol again"})
        kept = [open(os.path.join(d, f), "rb").read()
                for d, _, fs in os.walk(self.b.kept) for f in fs]
        self.assertEqual(kept, [b"josh was here"])
        os.unlink(os.path.join(self.b.root, "Family", "a.txt"))
        self.go()
        self.same({"a.txt": b"carol again"})

    def test_new_and_renamed_shared_folders(self):
        self.go()
        self.write(self.a, "Music/song.txt", b"la")
        self.go()
        f = [f for f in self.carol.get("/api/folders")["folders"]
             if f["name"] == "Music"][0]
        self.assertEqual(len(f["people"]), 1)            # shared with nobody yet
        self.assertFalse(os.path.exists(os.path.join(self.b.root, "Music")))
        self.write(self.b, "Music/mine.txt", b"my own")
        self.go()
        self.carol.post(f"/api/folders/{f['id']}/share", username="josh", role="edit")
        self.josh.post(f"/api/folders/{f['id']}/answer", yes=True)
        self.go()
        self.assertEqual(self.tree(self.b, "Music (Carol)"), {"song.txt": b"la"})
        self.assertEqual(self.tree(self.b, "Music"), {"mine.txt": b"my own"})
        os.rename(os.path.join(self.a.root, "Music"),
                  os.path.join(self.a.root, "Songs"))
        self.go()
        self.assertEqual(self.tree(self.b, "Songs"), {"song.txt": b"la"})
        self.assertEqual(len(self.carol.get("/api/folders")["folders"]), 2)

    def test_taken_out_keeps_a_copy(self):
        fid = self.shared()
        self.write(self.a, "Family/a.txt", b"one")
        self.go()
        self.carol.post(f"/api/folders/{fid}/remove-person", username="josh")
        self.go()
        self.assertFalse(os.path.exists(os.path.join(self.b.root, "Family")))
        self.assertEqual([f for _, _, fs in os.walk(self.b.kept) for f in fs
                          if f == "a.txt"], ["a.txt"])
        self.assertEqual(self.tree(self.a), {"a.txt": b"one"})

    def test_not_on_this_computer(self):
        fid = self.shared()
        self.write(self.a, "Family/a.txt", b"one")
        self.go()
        self.b.set_wanted(fid, False)
        self.write(self.a, "Family/b.txt", b"two")
        self.go()
        self.assertEqual(self.tree(self.b), {"a.txt": b"one"})
        self.b.set_wanted(fid, True)
        self.go()
        self.same({"a.txt": b"one", "b.txt": b"two"})

    def test_bad_server_can_not_reach_outside(self):
        self.shared()
        self.go()
        base = os.path.join(self.b.root, "Family")
        for bad in ("../../x", "/tmp/x", "a/../../x", ".honey-bun-folder"):
            self.assertRaises(names.BadName, self.b.target, base, bad)
        os.symlink(self.tmp, os.path.join(base, "out"))
        self.write(self.a, "Family/out/x.txt", b"evil")
        self.go(tidy=False)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "x.txt")))

    def test_names_windows_can_not_store(self):
        self.shared()
        self.write(self.a, "Family/what?.txt", b"one")
        self.write(self.a, "Family/ok.txt", b"two")
        self.write(self.a, "loose.txt", b"three")
        self.go(tidy=False)
        self.assertEqual(self.tree(self.b), {"ok.txt": b"two"})
        self.assertEqual(len(self.a.problems), 2)

    def test_someone_else_signs_in_here(self):
        self.write(self.a, "Diary/a.txt", b"private")
        self.go()
        s = sync.Sync(self.josh, self.a.root, os.path.join(self.tmp, "other"), "Josh")
        self.addCleanup(s.stop)
        self.go(s, tidy=False)
        self.assertNotIn("Diary", [f["name"] for f in
                                   self.josh.get("/api/folders")["folders"]])
        self.assertTrue(any("another Honey Bun account" in p for p in s.problems))

    def test_second_computer_of_the_same_person(self):
        self.write(self.a, "Diary/a.txt", b"private")
        self.go()
        c = self.computer(self.carol, "Carol", " laptop")
        self.go(self.a, c)
        self.assertEqual(self.tree(c, "Diary"), {"a.txt": b"private"})

    def test_random_changes_end_up_the_same(self):
        import random
        rnd = random.Random(7)
        self.shared()
        self.go()
        written = set()
        for turn in range(25):
            for comp in (self.a, self.b):
                for _ in range(rnd.randint(0, 3)):
                    path = rnd.choice(["a", "b", "d/a", "d/b", "e/f/a"]) + ".txt"
                    full = os.path.join(comp.root, "Family", *path.split("/"))
                    if rnd.random() < 0.3 and os.path.exists(full):
                        os.unlink(full)
                    else:
                        data = f"{turn} {comp.my_name} {rnd.random()}".encode()
                        self.write(comp, "Family/" + path, data)
                        written.add(data)
                if rnd.random() < 0.6:
                    comp.round()
            if rnd.random() < 0.4:
                self.go(tidy=False)
                self.same()
        self.go(tidy=False)
        self.same()

    def test_by_itself(self):
        """The real threads: a change arrives without anybody asking."""
        self.shared()
        self.go()
        old = sync.LOOK_EVERY
        sync.LOOK_EVERY = 0.3
        self.addCleanup(setattr, sync, "LOOK_EVERY", old)
        self.a.start()
        self.b.start()
        self.write(self.a, "Family/live.txt", b"hello")
        end = time.time() + 20
        want = os.path.join(self.b.root, "Family", "live.txt")
        while not os.path.exists(want) and time.time() < end:
            time.sleep(0.1)
        self.assertTrue(os.path.exists(want))


if __name__ == "__main__":
    unittest.main()
