#!/usr/bin/env python3
"""The Honey Bun server: it keeps the files and says who may see them.

Honey Bun. Copyright (C) 2026 Carol and Josh (jhdrummer3).
License: GNU Affero General Public License, version 3 or later.

Python's own web server and SQLite, no other libraries. People can only join
with an invite code from an administrator, and there are no public links: a
file can be read only by the people in its folder.

Run:  honey-bun-server --port 8490 --data FOLDER
The first account needs the setup code, which is in FOLDER/setup-code.txt.
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import smtplib
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from honey_bun import VERSION, api, mail, names  # noqa: E402

GB = 1000 ** 3
KEEP_DAYS = 30          # deleted files and earlier versions
SESSION_DAYS = 180
INVITE_DAYS = 14
WAIT_SECONDS = 25
MAX_JSON = 256 * 1024
MAX_ENTRIES = 200000    # in one shared folder
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,29}")
CODE_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"   # none that sound or look alike

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  pw_hash BLOB NOT NULL, pw_salt BLOB NOT NULL,
  email TEXT, is_admin INTEGER NOT NULL DEFAULT 0, space INTEGER NOT NULL,
  created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created REAL NOT NULL,
  used REAL NOT NULL);
CREATE TABLE IF NOT EXISTS invites (
  code_hash TEXT PRIMARY KEY, made_by INTEGER NOT NULL, created REAL NOT NULL,
  email TEXT, folder_id INTEGER, role TEXT, may_join INTEGER NOT NULL DEFAULT 1,
  proof INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS email_checks (
  code_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, email TEXT NOT NULL,
  created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS signups (
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL, email TEXT NOT NULL, pw_hash BLOB NOT NULL,
  pw_salt BLOB NOT NULL, created REAL NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users(email);
CREATE TABLE IF NOT EXISTS folders (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  owner INTEGER NOT NULL, seq INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS members (
  folder_id INTEGER NOT NULL, user_id INTEGER NOT NULL, role TEXT NOT NULL,
  joined INTEGER NOT NULL, invited_by INTEGER, PRIMARY KEY (folder_id, user_id));
CREATE TABLE IF NOT EXISTS files (
  folder_id INTEGER NOT NULL, key TEXT NOT NULL, path TEXT NOT NULL,
  kind TEXT NOT NULL, size INTEGER NOT NULL, sha TEXT NOT NULL,
  mtime REAL NOT NULL, rev INTEGER NOT NULL, by_id INTEGER, at REAL NOT NULL,
  PRIMARY KEY (folder_id, key));
CREATE TABLE IF NOT EXISTS versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, folder_id INTEGER NOT NULL,
  path TEXT NOT NULL, size INTEGER NOT NULL, sha TEXT NOT NULL,
  mtime REAL NOT NULL, by_id INTEGER, at REAL NOT NULL, gone_by INTEGER,
  gone_at REAL NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity (
  id INTEGER PRIMARY KEY AUTOINCREMENT, folder_id INTEGER NOT NULL,
  user_id INTEGER, who TEXT NOT NULL, action TEXT NOT NULL, item TEXT NOT NULL,
  at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS counter (id INTEGER PRIMARY KEY, n INTEGER NOT NULL);
INSERT OR IGNORE INTO counter VALUES (1, 0);
CREATE INDEX IF NOT EXISTS files_sha ON files(sha);
CREATE INDEX IF NOT EXISTS versions_sha ON versions(sha);
CREATE INDEX IF NOT EXISTS versions_folder ON versions(folder_id, path);
CREATE INDEX IF NOT EXISTS activity_folder ON activity(folder_id, id);
"""


class ApiError(Exception):
    def __init__(self, status, message, code=""):
        super().__init__(message)
        self.status, self.message, self.code = status, message, code


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def pw_digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1,
                          dklen=32)


def new_code():
    return "-".join("".join(secrets.choice(CODE_LETTERS) for _ in range(4))
                    for _ in range(4))


def tidy_code(code):
    return re.sub(r"[^a-z0-9]", "", str(code).lower())


def text(body, field, limit, words):
    value = body.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, f"Please fill in {words}.")
    value = value.strip()
    if len(value) > limit or any(ord(c) < 32 for c in value):
        raise ApiError(400, f"Please make {words} shorter and simpler.")
    return value


def password_field(body, field="password"):
    value = body.get(field)
    if not isinstance(value, str) or len(value) < 10:
        raise ApiError(400, "Please use a password of at least 10 letters. "
                            "Three or four words together work well.")
    if len(value) > 500:
        raise ApiError(400, "That password is too long.")
    return value


class Store:
    def __init__(self, folder, space=10 * GB, reserve=5 * GB, max_file=20 * GB):
        self.folder, self.space = folder, space
        self.reserve, self.max_file = reserve, max_file
        self.blobs = os.path.join(folder, "blobs")
        self.incoming = os.path.join(folder, "incoming")
        for d in (folder, self.blobs, self.incoming):
            os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
        for name in os.listdir(self.incoming):      # left by a sudden stop
            os.unlink(os.path.join(self.incoming, name))
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.stopping = False
        self.tries = {}
        self.tickets = {}        # for opening a file by its link: see ticket()
        self.db = sqlite3.connect(os.path.join(folder, "honey-bun.db"),
                                  check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.db.commit()
        self.setup_file = os.path.join(folder, "setup-code.txt")
        if not self.one("SELECT 1 FROM users") and not os.path.exists(self.setup_file):
            fd = os.open(self.setup_file, os.O_WRONLY | os.O_CREAT, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(new_code() + "\n")

    def q(self, sql, args=()):
        return self.db.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        return self.db.execute(sql, args).fetchone()

    def change(self):
        """With this around it, a change is saved whole or not at all."""
        return Change(self)

    # ---------- people ----------
    def person(self, uid):
        row = self.one("SELECT username, name FROM users WHERE id=?", (uid,))
        return dict(row) if row else {"username": "", "name": "somebody who left"}

    def free_username(self, username):
        username = username.lower()
        if not USERNAME.fullmatch(username):
            raise ApiError(400, "A user name has 3 to 30 letters or numbers, with "
                                "no spaces.")
        if self.one("SELECT 1 FROM users WHERE username=? UNION ALL SELECT 1 FROM "
                    "signups WHERE username=?", (username, username)):
            raise ApiError(409, "Somebody already has that user name. "
                                "Please choose another.")
        return username

    def signups(self, uid):
        """Who asks for an account. Only administrators see it."""
        if not self.one("SELECT is_admin FROM users WHERE id=?", (uid,))[0]:
            return []
        return [dict(r) for r in self.q("SELECT id, username, name, email, created "
                                        "FROM signups ORDER BY id")]

    def add_user(self, username, name, password, admin):
        username = self.free_username(username)
        salt = secrets.token_bytes(16)
        uid = self.db.execute(
            "INSERT INTO users (username,name,pw_hash,pw_salt,is_admin,space,"
            "created) VALUES (?,?,?,?,?,?,?)",
            (username, name, pw_digest(password, salt), salt, int(admin),
             self.space, time.time())).lastrowid
        self.add_folder(uid, "My Files")
        return uid

    def new_session(self, uid):
        token = secrets.token_urlsafe(32)
        now = time.time()
        self.db.execute("INSERT INTO sessions VALUES (?,?,?,?)",
                        (digest(token), uid, now, now))
        return token

    def set_password(self, uid, password):
        salt = secrets.token_bytes(16)
        self.db.execute("UPDATE users SET pw_hash=?, pw_salt=? WHERE id=?",
                        (pw_digest(password, salt), salt, uid))
        self.db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))

    def slow_down(self, who, most=8, seconds=600):
        """Too many wrong passwords or codes: wait a while."""
        now = time.time()
        if len(self.tries) > 5000:
            self.tries = {k: v for k, v in self.tries.items()
                          if v and v[-1] > now - seconds}
        recent = [t for t in self.tries.get(who, []) if t > now - seconds]
        self.tries[who] = recent
        if len(recent) >= most:
            raise ApiError(429, "Too many tries. Please wait ten minutes and "
                                "try again.")

    def failed(self, who):
        self.tries.setdefault(who, []).append(time.time())

    def used_space(self, uid):
        return self.one("SELECT COALESCE(SUM(size),0) FROM files WHERE folder_id "
                        "IN (SELECT id FROM folders WHERE owner=?)", (uid,))[0]

    def remove_user(self, uid):
        for f in self.q("SELECT id FROM folders WHERE owner=?", (uid,)):
            self.drop_folder(f["id"])
        for row in self.q("SELECT folder_id FROM members WHERE user_id=?", (uid,)):
            self.bump(row["folder_id"])
        self.db.execute("DELETE FROM members WHERE user_id=?", (uid,))
        self.db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        self.db.execute("DELETE FROM invites WHERE made_by=?", (uid,))
        self.db.execute("DELETE FROM email_checks WHERE user_id=?", (uid,))
        self.db.execute("DELETE FROM users WHERE id=?", (uid,))

    # ---------- invitations by email ----------
    def settings(self):
        try:
            with open(os.path.join(self.folder, "settings.json"),
                      encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def save_settings(self, data):
        path = os.path.join(self.folder, "settings.json")
        fd = os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(path + ".new", path)

    def invite(self, code):
        """A living invitation, or None. Its maker must still own the folder."""
        row = self.one("SELECT * FROM invites WHERE code_hash=? AND created>?",
                       (digest(tidy_code(code)), time.time() - INVITE_DAYS * 86400))
        if row and row["folder_id"] and not self.one(
                "SELECT 1 FROM folders WHERE id=? AND owner=?",
                (row["folder_id"], row["made_by"])):
            return None
        return row

    def add_invite(self, uid, may_join, email=None, folder=None, role=None):
        if email:              # a new one takes the place of the old one
            self.db.execute("DELETE FROM invites WHERE email=? AND folder_id IS ?",
                            (email, folder))
        code = new_code()
        self.db.execute("INSERT INTO invites VALUES (?,?,?,?,?,?,?,0)",
                        (digest(tidy_code(code)), uid, time.time(), email, folder,
                         role, int(may_join)))
        return code

    def use_invite(self, row, uid):
        """Somebody accepted: into the folder, and the code is used up."""
        fid = row["folder_id"]
        if row["proof"] and not self.one("SELECT 1 FROM users WHERE email=?",
                                         (row["email"],)):
            self.db.execute("UPDATE users SET email=? WHERE id=? AND email IS NULL",
                            (row["email"], uid))
        self.db.execute("DELETE FROM invites WHERE code_hash=?", (row["code_hash"],))
        if fid:
            there = self.one("SELECT joined FROM members WHERE folder_id=? AND "
                             "user_id=?", (fid, uid))
            if not there:
                self.db.execute("INSERT INTO members VALUES (?,?,?,1,?)",
                                (fid, uid, row["role"], row["made_by"]))
            elif not there["joined"]:
                self.db.execute("UPDATE members SET joined=1 WHERE folder_id=? AND "
                                "user_id=?", (fid, uid))
            if not there or not there["joined"]:
                self.log(fid, uid, "joined", "the folder")
            self.bump(fid)

    # ---------- folders ----------
    def add_folder(self, uid, name):
        fid = self.db.execute(
            "INSERT INTO folders (name,owner,seq,created) VALUES (?,?,?,?)",
            (name, uid, self.next(), time.time())).lastrowid
        self.db.execute("INSERT INTO members VALUES (?,?,'owner',1,NULL)",
                        (fid, uid))
        return fid

    def drop_folder(self, fid):
        for table in ("members", "files", "versions", "activity", "invites"):
            self.db.execute(f"DELETE FROM {table} WHERE folder_id=?", (fid,))
        self.db.execute("DELETE FROM folders WHERE id=?", (fid,))

    def next(self):
        self.db.execute("UPDATE counter SET n=n+1 WHERE id=1")
        return self.one("SELECT n FROM counter")[0]

    def bump(self, fid):
        n = self.next()
        self.db.execute("UPDATE folders SET seq=? WHERE id=?", (n, fid))
        return n

    def access(self, uid, fid, need="view"):
        """The folder, if this person may do this in it."""
        row = self.one("SELECT f.*, m.role FROM folders f JOIN members m ON "
                       "m.folder_id=f.id WHERE f.id=? AND m.user_id=? AND "
                       "m.joined=1", (fid, uid))
        if not row:       # the same answer whether or not the folder exists
            raise ApiError(404, "That folder is not shared with you.", "no-folder")
        if need == "owner" and row["role"] != "owner":
            raise ApiError(403, "Only the owner of the folder can do that.",
                           "not-allowed")
        if need == "edit" and row["role"] == "view":
            raise ApiError(403, "You can look at this folder, but not change it.",
                           "not-allowed")
        return row

    def folder_json(self, row, uid):
        people = [dict(self.person(m["user_id"]), role=m["role"],
                       joined=bool(m["joined"]))
                  for m in self.q("SELECT * FROM members WHERE folder_id=? ORDER "
                                  "BY role='owner' DESC, user_id", (row["id"],))]
        n = self.one("SELECT COUNT(*), COALESCE(SUM(size),0) FROM files WHERE "
                     "folder_id=? AND kind='file'", (row["id"],))
        emails = [dict(r) for r in self.q(
            "SELECT email, role FROM invites WHERE folder_id=? AND made_by=? AND "
            "created>? ORDER BY created", (row["id"], uid,
                                           time.time() - INVITE_DAYS * 86400))]
        return {"id": row["id"], "name": row["name"], "seq": row["seq"],
                "emails": emails,
                "owner": self.person(row["owner"]), "role": row["role"],
                "yours": row["owner"] == uid, "people": people,
                "files": n[0], "size": n[1]}

    def overview(self, uid):
        rows = self.q("SELECT f.*, m.role, m.joined, m.invited_by FROM folders f "
                      "JOIN members m ON m.folder_id=f.id WHERE m.user_id=? "
                      "ORDER BY f.name COLLATE NOCASE, f.id", (uid,))
        return {"folders": [self.folder_json(r, uid) for r in rows if r["joined"]],
                "invitations": [
                    {"id": r["id"], "name": r["name"], "role": r["role"],
                     "from": self.person(r["invited_by"] or r["owner"])}
                    for r in rows if not r["joined"]],
                "signups": self.signups(uid),
                "mark": self.mark(uid)}

    def mark(self, uid):
        """Changes whenever something this person can see has changed."""
        rows = self.q("SELECT f.id, f.seq, m.role, m.joined FROM folders f JOIN "
                      "members m ON m.folder_id=f.id WHERE m.user_id=? ORDER BY "
                      "f.id", (uid,))
        return digest(json.dumps([[list(r) for r in rows], [
            s["id"] for s in self.signups(uid)]]))[:20]

    # ---------- files ----------
    def blob(self, sha):
        return os.path.join(self.blobs, sha[:2], sha)

    def entry(self, fid, path):
        return self.one("SELECT * FROM files WHERE folder_id=? AND key=?",
                        (fid, names.key(path)))

    def entry_json(self, r):
        return {"path": r["path"], "kind": r["kind"], "size": r["size"],
                "sha256": r["sha"], "mtime": r["mtime"], "rev": r["rev"],
                "by": self.person(r["by_id"])["name"], "at": r["at"]}

    def under(self, fid, path):
        """Everything inside a folder in a shared folder."""
        start = names.key(path) + "/"
        return self.q("SELECT * FROM files WHERE folder_id=? AND "
                      "substr(key,1,?)=? ORDER BY key", (fid, len(start), start))

    def keep_version(self, row, uid, reason):
        if row["kind"] == "file":
            self.db.execute(
                "INSERT INTO versions (folder_id,path,size,sha,mtime,by_id,at,"
                "gone_by,gone_at,reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (row["folder_id"], row["path"], row["size"], row["sha"],
                 row["mtime"], row["by_id"], row["at"], uid, time.time(), reason))

    def make_parents(self, fid, path, uid):
        """Makes the folders above a path, and uses their names as they are."""
        parts, done = path.split("/"), []
        for part in parts[:-1]:
            here = "/".join(done + [part])
            row = self.entry(fid, here)
            if not row:
                self.write(fid, here, "dir", 0, "", 0, uid)
            elif row["kind"] != "dir":
                raise ApiError(409, f"{row['path']} is a file, not a folder.",
                               "conflict")
            done.append(row["path"].split("/")[-1] if row else part)
        return "/".join(done + parts[-1:])

    def write(self, fid, path, kind, size, sha, mtime, uid):
        rev = self.bump(fid)
        self.db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (fid, names.key(path), path, kind, size, sha, mtime, rev,
                         uid, time.time()))
        return rev

    def put(self, fid, path, size, sha, mtime, uid, base):
        """A new or changed file. base is the revision the person had: when it
        is not the newest, nobody's work is replaced."""
        path = self.make_parents(fid, path, uid)
        row = self.entry(fid, path)
        if base != (row["rev"] if row else 0):
            raise ApiError(409, "Somebody else changed that file first.",
                           "conflict")
        if row and row["kind"] == "dir":
            raise ApiError(409, "There is a folder with that name.", "conflict")
        if not row:
            self.room_for_entries(fid, 1)
        if row and row["sha"] != sha:
            self.keep_version(row, uid, "replaced")
        rev = self.write(fid, row["path"] if row else path, "file", size, sha,
                         mtime, uid)
        self.log(fid, uid, "changed" if row else "added", path)
        return rev

    def room_for_entries(self, fid, more):
        if self.one("SELECT COUNT(*) FROM files WHERE folder_id=?",
                    (fid,))[0] + more > MAX_ENTRIES:
            raise ApiError(507, "That folder has too many files in it.", "full")

    def check_room(self, folder, size, replaced=0):
        if size > self.max_file:
            raise ApiError(413, "That file is too big. The most is "
                                f"{names.size_words(self.max_file)}.", "full")
        owner = self.one("SELECT * FROM users WHERE id=?", (folder["owner"],))
        if self.used_space(owner["id"]) - replaced + size > owner["space"]:
            raise ApiError(507, f"There is no room left. {owner['name']}, who owns "
                                "this folder, has used all of the space of "
                                f"{names.size_words(owner['space'])}.", "full")

    def log(self, fid, uid, action, item):
        self.db.execute(
            "INSERT INTO activity (folder_id,user_id,who,action,item,at) VALUES "
            "(?,?,?,?,?,?)", (fid, uid, self.person(uid)["name"], action, item,
                              time.time()))

    def clean(self):
        """Forget what was kept for long enough, and files nobody has."""
        old = time.time() - KEEP_DAYS * 86400
        with self.change():
            self.db.execute("DELETE FROM versions WHERE gone_at<?", (old,))
            self.db.execute("DELETE FROM activity WHERE at<?", (old,))
            self.db.execute("DELETE FROM signups WHERE created<?", (old,))
            for table in ("invites", "email_checks"):
                self.db.execute(f"DELETE FROM {table} WHERE created<?",
                                (time.time() - INVITE_DAYS * 86400,))
            self.db.execute("DELETE FROM sessions WHERE used<?",
                            (time.time() - SESSION_DAYS * 86400,))
        with self.lock:
            for sub in os.listdir(self.blobs):
                for sha in os.listdir(os.path.join(self.blobs, sub)):
                    if not self.one("SELECT 1 FROM files WHERE sha=? UNION ALL "
                                    "SELECT 1 FROM versions WHERE sha=?",
                                    (sha, sha)):
                        os.unlink(os.path.join(self.blobs, sub, sha))

    def close(self):
        with self.lock:
            self.stopping = True
            self.changed.notify_all()
            self.db.close()


class Change:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        self.store.lock.acquire()

    def __exit__(self, kind, *_):
        try:
            if kind:
                self.store.db.rollback()
            else:
                self.store.db.commit()
                self.store.changed.notify_all()
        finally:
            self.store.lock.release()


ROUTES = []


def route(method, pattern, signed_in=True):
    def add(fn):
        ROUTES.append((method, re.compile(pattern), fn, signed_in))
        return fn
    return add


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "HoneyBun"
    sys_version = ""
    timeout = 90
    store = None
    behind_proxy = False
    quiet = True

    def log_message(self, fmt, *args):
        if not self.quiet:
            sys.stderr.write(f"{self.command} {urlsplit(self.path).path} "
                             f"{args[1] if len(args) > 1 else ''}\n")

    def address(self):
        if self.behind_proxy:       # the proxy adds the last one itself
            seen = self.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
            if seen:
                return seen
        return self.client_address[0]

    def handle_any(self):
        self.body_left = 0
        try:
            url = urlsplit(self.path)
            self.query = {k: v[-1] for k, v in
                          parse_qs(url.query, keep_blank_values=True).items()}
            if self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                raise ApiError(411, "The size must be sent first.")
            try:
                self.body_left = int(self.headers.get("Content-Length") or 0)
                if self.body_left < 0:
                    raise ValueError
            except ValueError:
                self.close_connection = True
                self.body_left = 0
                raise ApiError(400, "That size is not a number.") from None
            for method, pattern, fn, signed_in in ROUTES:
                m = pattern.fullmatch(url.path)
                if m and method == self.command:
                    self.user = self.who() if signed_in else None
                    answer = fn(self, *[int(g) if g.isdigit() else g
                                       for g in m.groups()])
                    if answer is not None:
                        self.send_json(200, answer)
                    return
            raise ApiError(404, "There is nothing here. This is a Honey Bun "
                                "server. Use the Honey Bun app to sign in.")
        except ApiError as e:
            self.send_json(e.status, {"error": e.message, "code": e.code})
        except names.BadName as e:
            self.send_json(400, {"error": str(e), "code": "bad-name"})
        except (BrokenPipeError, ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as e:        # never show the inside to the outside
            sys.stderr.write(f"Problem in {self.command}: {type(e).__name__}: {e}\n")
            self.close_connection = True
            try:
                self.send_json(500, {"error": "The server had a problem.",
                                     "code": "server"})
            except OSError:
                pass

    do_GET = do_POST = do_PUT = do_DELETE = handle_any

    def who(self):
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        with self.store.lock:
            row = self.store.one(
                "SELECT u.*, s.used, s.token_hash FROM sessions s JOIN users u ON "
                "u.id=s.user_id WHERE s.token_hash=? AND s.used>?",
                (digest(token), time.time() - SESSION_DAYS * 86400))
            if not row:
                raise ApiError(401, "Please sign in.", "sign-in")
            if row["used"] < time.time() - 3600:
                with self.store.change():
                    self.store.db.execute(
                        "UPDATE sessions SET used=? WHERE token_hash=?",
                        (time.time(), row["token_hash"]))
        return row

    def body(self):
        if self.body_left > MAX_JSON:
            raise ApiError(413, "That is too long.")
        raw = self.rfile.read(self.body_left)
        self.body_left = 0
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ApiError(400, "That was not understood.")
        return data

    def send_json(self, status, data):
        if self.body_left:           # something was sent that nobody read
            while 0 < self.body_left <= 4 << 20:
                got = len(self.rfile.read(min(1 << 20, self.body_left)))
                self.body_left = self.body_left - got if got else 0
            self.close_connection = True
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.safe_headers()
        self.end_headers()
        self.wfile.write(raw)

    def safe_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        if self.close_connection:
            self.send_header("Connection", "close")

    def send_page(self, words, status=200):
        raw = words.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src "
                         "'unsafe-inline'; form-action 'self'; base-uri 'none'; "
                         "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def form(self):
        if self.body_left > MAX_JSON:
            raise ApiError(413, "That is too long.")
        raw = self.rfile.read(self.body_left)
        self.body_left = 0
        return {k: v[-1] for k, v in parse_qs(raw.decode("utf-8", "replace"),
                                              keep_blank_values=True).items()}

    def path_arg(self):
        return names.check_path(self.query.get("path", ""))

    def number_arg(self, field, default=0):
        try:
            value = float(self.query.get(field, default))
            if not 0 <= value < 1e12:
                raise ValueError
            return value
        except ValueError:
            raise ApiError(400, f"{field} is not a number.") from None

    def send_blob(self, sha, size, name):
        try:
            f = open(self.store.blob(sha), "rb")
        except OSError:
            raise ApiError(410, "The server lost that file.", "lost") from None
        with f:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition",
                             "attachment; filename*=UTF-8''" + quote(name, safe=""))
            self.send_header("Content-Length", str(size))
            self.send_header("X-Sha256", sha)
            self.safe_headers()
            self.end_headers()
            shutil.copyfileobj(f, self.wfile, 1 << 20)


# ---------- accounts ----------
@route("GET", "/api/hello", signed_in=False)
def hello(h):
    with h.store.lock:
        fresh = h.store.one("SELECT 1 FROM users") is None
    return {"app": "honey-bun", "version": VERSION, "new": fresh}


@route("POST", "/api/join", signed_in=False)
def join(h):
    return {"token": join_with(h, h.body())}


def join_with(h, b):
    s = h.store
    who = "join " + h.address()
    code = tidy_code(b.get("code", ""))
    name = text(b, "name", 60, "your name")
    username = text(b, "username", 30, "a user name")
    password = password_field(b)
    with s.change():
        s.slow_down(who)
        first = s.one("SELECT 1 FROM users") is None
        if first:
            with open(s.setup_file) as f:
                good = hmac.compare_digest(tidy_code(f.read()).encode(),
                                           code.encode())
        else:
            good = s.invite(code)
            if good and not good["may_join"]:
                raise ApiError(403, "That invitation is only for people who already "
                                    "have an account.")
        if not good:
            s.failed(who)
            raise ApiError(403, "That code is not right, or it was used already. "
                                "Ask the person who runs Honey Bun for a new one.")
        uid = s.add_user(username, name, password, first)
        if not first:
            s.use_invite(good, uid)
        token = s.new_session(uid)
    if first:
        os.unlink(s.setup_file)
    return token


def ask_for_account(h, b):
    """Signing up: an administrator has to say yes first."""
    s, who = h.store, "sign-up " + h.address()
    name = text(b, "name", 60, "your name")
    username = text(b, "username", 30, "a user name")
    to, password = email_field(b), password_field(b)
    salt = secrets.token_bytes(16)
    with s.change():
        s.slow_down(who, most=5, seconds=3600)
        if not s.one("SELECT 1 FROM users") or not s.settings().get("sign_up", True):
            raise ApiError(403, "Nobody can sign up here right now. Ask the person who "
                                "runs Honey Bun for an invitation.")
        if s.one("SELECT COUNT(*) FROM signups")[0] >= 200:
            raise ApiError(429, "Too many people are waiting. Please try again later.")
        s.db.execute("INSERT INTO signups (username,name,email,pw_hash,pw_salt,created) "
                     "VALUES (?,?,?,?,?,?)",
                     (s.free_username(username), name, to, pw_digest(password, salt),
                      salt, time.time()))
        s.failed(who)


@route("POST", "/api/sign-up", signed_in=False)
def sign_up(h):
    ask_for_account(h, h.body())
    return {}


@route("GET", "/", signed_in=False)
def home_page(h):
    h.send_page(mail.HOME)


WEB = os.path.join(os.path.dirname(os.path.realpath(__file__)), "web")
WEB_FILES = {"": ("index.html", "text/html; charset=utf-8"),
             "app.js": ("app.js", "text/javascript; charset=utf-8"),
             "style.css": ("style.css", "text/css; charset=utf-8"),
             "icon.png": ("icon.png", "image/png"),
             "manifest.webmanifest": ("manifest.webmanifest",
                                      "application/manifest+json")}


@route("GET", "/app", signed_in=False)
def phone_start(h):
    h.send_page(mail.page("Honey Bun", '<p><a href="app/">Open Honey Bun</a></p>'))


@route("GET", r"/app/([a-z.]*)", signed_in=False)
def phone_app(h, name):
    """Honey Bun for iPhones, Android phones and other browsers."""
    if name not in WEB_FILES:
        raise ApiError(404, "There is nothing here.")
    file, kind = WEB_FILES[name]
    with open(os.path.join(WEB, file), "rb") as f:
        raw = f.read()
    h.send_response(200)
    h.send_header("Content-Type", kind)
    h.send_header("Content-Length", str(len(raw)))
    h.send_header("Cache-Control", "no-cache")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("Referrer-Policy", "no-referrer")
    h.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                  "style-src 'self'; img-src 'self'; connect-src 'self'; manifest-src "
                  "'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
    h.end_headers()
    h.wfile.write(raw)


@route("GET", "/signup", signed_in=False)
def sign_up_form(h):
    h.send_page(mail.sign_up_page({}))


@route("POST", "/signup", signed_in=False)
def sign_up_answer(h):
    b = h.form()
    try:
        if b.get("password") != b.get("again"):
            raise ApiError(400, "The two passwords are not the same.")
        ask_for_account(h, b)
    except ApiError as e:
        return h.send_page(mail.sign_up_page(b, e.message), e.status)
    h.send_page(mail.page("You signed up", "<p>The person who runs Honey Bun is asked "
                          "to let you in. After that, sign in with the app.</p><p>"
                          f'<a href="{mail.APP}">Get the Honey Bun app</a></p>'))


@route("POST", "/api/admin/sign-up")
def answer_sign_up(h):
    admin_only(h)
    b, s = h.body(), h.store
    with s.change():
        row = s.one("SELECT * FROM signups WHERE id=?", (b.get("id"),)) \
            if isinstance(b.get("id"), int) else None
        if not row:
            raise ApiError(404, "Somebody answered that already.")
        s.db.execute("DELETE FROM signups WHERE id=?", (row["id"],))
        if b.get("yes") is not True:
            return {"sent": False}
        uid = s.add_user(row["username"], row["name"], secrets.token_hex(16), False)
        s.db.execute("UPDATE users SET pw_hash=?, pw_salt=? WHERE id=?",
                     (row["pw_hash"], row["pw_salt"], uid))
    settings = s.settings()
    if not settings.get("host"):
        return {"sent": False}
    try:
        post_letter(settings, row["email"], "Your Honey Bun account is ready",
                    f"Hello {row['name']},\n\nYou can sign in to Honey Bun now.\n\n"
                    f"Address of the server: {settings['public']}\nUser name: "
                    f"{row['username']}\n\nGet the app here:\n{mail.APP}\n", mail.APP,
                    "Honey Bun for Sona and Windows")
    except ApiError:
        return {"sent": False}
    return {"sent": True}


@route("POST", "/api/sign-in", signed_in=False)
def sign_in(h):
    uid = check_sign_in(h, h.body())
    with h.store.change():
        return {"token": h.store.new_session(uid)}


def check_sign_in(h, b):
    s = h.store
    username = str(b.get("username", "")).strip().lower()[:30]
    password = str(b.get("password", ""))[:500]
    whos = ("sign-in " + h.address(), "sign-in name " + username)
    with s.lock:
        s.slow_down(whos[0], most=30)
        s.slow_down(whos[1])
        row = s.one("SELECT * FROM users WHERE username=?", (username,))
    # The same work for a name that is not there, so the time tells nothing.
    given = pw_digest(password, row["pw_salt"] if row else b"0" * 16)
    if not row or not hmac.compare_digest(given, row["pw_hash"]):
        with s.lock:
            for who in whos:
                s.failed(who)
            ask = None if row else s.one("SELECT * FROM signups WHERE username=?",
                                         (username,))
        if ask and hmac.compare_digest(pw_digest(password, ask["pw_salt"]),
                                       ask["pw_hash"]):
            raise ApiError(403, "Your sign up has not been answered yet. Please try "
                                "again later.", "waiting")
        raise ApiError(403, "That user name and password do not go together.")
    return row["id"]


@route("POST", "/api/sign-out")
def sign_out(h):
    with h.store.change():
        h.store.db.execute("DELETE FROM sessions WHERE token_hash=?",
                           (h.user["token_hash"],))
    return {}


@route("GET", "/api/me")
def me(h):
    with h.store.lock:
        return {"username": h.user["username"], "name": h.user["name"],
                "admin": bool(h.user["is_admin"]), "space": h.user["space"],
                "email": h.user["email"] or "",
                "used": h.store.used_space(h.user["id"]), "keep_days": KEEP_DAYS}


def check_own_password(h, b):
    who = "sign-in name " + h.user["username"]
    with h.store.lock:
        h.store.slow_down(who)
    given = pw_digest(str(b.get("old", ""))[:500], h.user["pw_salt"])
    if not hmac.compare_digest(given, h.user["pw_hash"]):
        with h.store.lock:
            h.store.failed(who)
        raise ApiError(403, "Your password now is not right.")


@route("POST", "/api/me/password")
def change_password(h):
    b = h.body()
    check_own_password(h, b)
    new = password_field(b)
    with h.store.change():
        h.store.set_password(h.user["id"], new)
        return {"token": h.store.new_session(h.user["id"])}


@route("POST", "/api/me/delete")
def delete_me(h):
    check_own_password(h, h.body())
    with h.store.change():
        last_admin_stays(h.store, h.user["id"])
        h.store.remove_user(h.user["id"])
    return {}


@route("GET", "/api/people")
def people(h):
    with h.store.lock:
        return {"people": [
            {"username": r["username"], "name": r["name"],
             "admin": bool(r["is_admin"]), "you": r["id"] == h.user["id"]}
            for r in h.store.q("SELECT * FROM users ORDER BY name COLLATE NOCASE")]}


# ---------- administrators ----------
def admin_only(h):
    if not h.user["is_admin"]:
        raise ApiError(403, "Only an administrator of Honey Bun can do that.")


def last_admin_stays(s, uid):
    if (s.one("SELECT is_admin FROM users WHERE id=?", (uid,))[0] and s.one(
            "SELECT COUNT(*) FROM users WHERE is_admin=1 AND id<>?", (uid,))[0] == 0
            and s.one("SELECT COUNT(*) FROM users")[0] > 1):
        raise ApiError(409, "Make somebody else an administrator first.")


@route("POST", "/api/invites")
def make_invite(h):
    admin_only(h)
    with h.store.change():
        code = h.store.add_invite(h.user["id"], True)
    return {"code": code, "days": INVITE_DAYS}


def post_letter(settings, to, subject, words, link, button):
    try:
        mail.send(settings, to, subject, words, link, button)
    except (OSError, smtplib.SMTPException, ValueError) as e:
        sys.stderr.write(f"An email was not sent: {type(e).__name__}\n")
        raise ApiError(502, "The server could not send the email. The person who runs "
                            "Honey Bun should look at the email settings.",
                       "mail") from None


def email_field(b):
    try:
        return mail.tidy(b.get("email", ""))
    except ValueError as e:
        raise ApiError(400, str(e)) from None


def count_letters(h):
    """So that nobody can use the server to pester people."""
    with h.store.lock:
        who = f"letters {h.user['id']}"
        h.store.slow_down(who, most=30, seconds=86400)
        h.store.failed(who)


@route("POST", "/api/email-invites")
def email_invite(h):
    """Invites an email address, into a folder or only to Honey Bun. When
    the server has no email account, the answer has the code, and the app
    puts it into an email in the person's own mail program."""
    b, s, uid = h.body(), h.store, h.user["id"]
    to, fid, role = email_field(b), b.get("folder"), b.get("role")
    settings, folder = s.settings(), None
    try:                 # how a phone reaches the server, for the link
        server = api.tidy_address(str(b["server"])) if b.get("server") else ""
    except ValueError as e:
        raise ApiError(400, str(e)) from None
    if fid is None:
        admin_only(h)
        role = None
    elif not isinstance(fid, int) or role not in ("edit", "view"):
        raise ApiError(400, "Please choose what the person may do.")
    count_letters(h)
    with s.change():
        if fid is not None:
            folder = s.access(uid, fid, "owner")["name"]
            if s.one("SELECT 1 FROM members m JOIN users u ON u.id=m.user_id WHERE "
                     "m.folder_id=? AND u.email=? AND m.joined=1", (fid, to)):
                raise ApiError(409, "That person is in the folder already.")
        may_join = bool(h.user["is_admin"] or settings.get("members_invite", True))
        code = s.add_invite(uid, may_join, to, fid, role)
        if fid is not None:
            s.bump(fid)
    if not settings.get("host"):
        answer = {"sent": False, "code": code, "days": INVITE_DAYS}
        if server:
            subject, words, _ = mail.invitation(h.user["name"], folder, role, server,
                                                code, INVITE_DAYS)
            answer.update(subject=subject, words=words)
        return answer
    send_invite(h, settings, to, folder, role, code, fid)
    return {"sent": True, "days": INVITE_DAYS}


def send_invite(h, settings, to, folder, role, code, fid):
    s = h.store
    subject, words, link = mail.invitation(h.user["name"], folder, role,
                                           settings["public"], code, INVITE_DAYS)
    try:
        post_letter(settings, to, subject, words, link, "Answer the invitation")
    except ApiError:
        with s.change():
            s.db.execute("DELETE FROM invites WHERE code_hash=?",
                         (digest(tidy_code(code)),))
            if fid is not None:
                s.bump(fid)
        raise
    # Only the server and the owner of that address have seen the code, so
    # whoever uses it owns the address.
    with s.change():
        s.db.execute("UPDATE invites SET proof=1 WHERE code_hash=?",
                     (digest(tidy_code(code)),))


@route("POST", r"/api/folders/(\d+)/cancel-email")
def cancel_email(h, fid):
    to, s = email_field(h.body()), h.store
    with s.change():
        s.access(h.user["id"], fid, "owner")
        s.db.execute("DELETE FROM invites WHERE folder_id=? AND email=?", (fid, to))
        s.bump(fid)
    return {}


@route("GET", "/api/admin/settings")
def get_settings(h):
    admin_only(h)
    data = h.store.settings()
    data["password"] = bool(data.get("password"))
    return data


@route("POST", "/api/admin/settings")
def set_settings(h):
    """The email account of the server. It is kept only after a test email."""
    admin_only(h)
    b, s = h.body(), h.store
    data = {"members_invite": b.get("members_invite") is True,
            "sign_up": b.get("sign_up", True) is True}
    if b.get("host"):
        try:
            public = api.tidy_address(str(b.get("public", "")))
            port = int(b.get("port"))
            if not 0 < port < 65536:
                raise ValueError
        except (ValueError, TypeError) as e:
            raise ApiError(400, str(e) if "address" in str(e) else
                           "The port has to be a number, such as 587.") from None
        old = s.settings()
        host = text(b, "host", 200, "the mail server")
        user = str(b.get("user", "")).strip()[:200]
        password = str(b.get("password") or "")[:500]
        if not password and (old.get("host"), old.get("user")) == (host, user):
            password = old.get("password", "")
        data.update(host=host, port=port, user=user, password=password,
                    sender=email_field({"email": b.get("sender")}), public=public)
        count_letters(h)
        post_letter(data, data["sender"], "Honey Bun can send email",
                    "This is a test. Invitations to Honey Bun will come from this "
                    "address.\n", "", "")
    with s.lock:
        s.save_settings(data)
    return {}


@route("POST", "/api/me/email")
def my_email(h):
    """The address counts only after its owner opened the link."""
    to, s = email_field(h.body()), h.store
    settings = s.settings()
    if not settings.get("host"):
        raise ApiError(409, "This server has no email account yet, so it can't check "
                            "your address. You do not need this to share by email.")
    count_letters(h)
    code = new_code()
    with s.change():
        s.db.execute("DELETE FROM email_checks WHERE user_id=?", (h.user["id"],))
        s.db.execute("INSERT INTO email_checks VALUES (?,?,?,?)",
                     (digest(tidy_code(code)), h.user["id"], to, time.time()))
    link = f"{settings['public']}/e/{code}"
    post_letter(settings, to, "Is this your email address?",
                f"Hello,\n\nThe Honey Bun account {h.user['username']} wants to use "
                f"this email address. If that is you, open this link:\n{link}\n\nIf it "
                "is not you, do nothing.\n", link, "Yes, this is my address")
    return {}


# ---------- the pages that the emails lead to ----------
LINK = r"((?:[a-z0-9]{4}-){3}[a-z0-9]{4})"


def gone(h):
    with h.store.lock:
        h.store.failed("link " + h.address())
    h.send_page(mail.page("This link does not work any more", "<p>It was used already, it "
                          "is too old, or it was taken back. Ask the person who sent it "
                          "for a new one.</p>"), 404)


def show_invite(h, row, given=None, problem="", status=200):
    s = h.store
    with s.lock:
        inviter = s.person(row["made_by"])["name"]
        folder = row["folder_id"] and s.one("SELECT name FROM folders WHERE id=?",
                                            (row["folder_id"],))["name"]
        known = row["proof"] and s.one("SELECT name FROM users WHERE email=?",
                                       (row["email"],))
    h.send_page(mail.answer_page(inviter, folder, row["role"],
                                 known["name"] if known else "", row["may_join"],
                                 given or {}, problem), status)


def find_invite(h, code):
    with h.store.lock:
        h.store.slow_down("link " + h.address(), most=20)
        return h.store.invite(code)


@route("GET", "/i/" + LINK, signed_in=False)
def invite_page(h, code):
    """Only shows the question: mail programs open links by themselves."""
    row = find_invite(h, code)
    if row:
        show_invite(h, row)
    else:
        gone(h)


@route("POST", "/i/" + LINK, signed_in=False)
def invite_answer(h, code):
    b, s = h.form(), h.store
    row, do = find_invite(h, code), b.get("do")
    if not row:
        return gone(h)
    if do == "no":
        with s.change():
            s.db.execute("DELETE FROM invites WHERE code_hash=?", (row["code_hash"],))
            if row["folder_id"]:
                if row["proof"]:
                    s.db.execute(
                        "DELETE FROM members WHERE folder_id=? AND joined=0 AND user_id="
                        "(SELECT id FROM users WHERE email=?)",
                        (row["folder_id"], row["email"]))
                s.bump(row["folder_id"])
        return h.send_page(mail.page("You said no", "<p>The invitation is gone. You can "
                                     "close this page.</p>"))
    try:
        if do == "join":
            if b.get("password") != b.get("again"):
                raise ApiError(400, "The two passwords are not the same.")
            token = join_with(h, dict(b, code=code))
            with s.change():             # the app signs in by itself later
                uid = s.one("SELECT user_id FROM sessions WHERE token_hash=?",
                            (digest(token),))[0]
                s.db.execute("DELETE FROM sessions WHERE token_hash=?",
                             (digest(token),))
        else:
            if do == "sign-in":
                uid = check_sign_in(h, b)
            elif do == "accept" and row["proof"]:
                known = s.one("SELECT id FROM users WHERE email=?", (row["email"],))
                if not known:
                    raise ApiError(400, "Please sign in, or make an account.")
                uid = known["id"]
            else:
                raise ApiError(400, "Please choose an answer.")
            with s.change():
                again = s.invite(code)     # it may have been used meanwhile
                if not again:
                    return gone(h)
                s.use_invite(again, uid)
    except ApiError as e:
        return show_invite(h, row, b, e.message, e.status)
    with s.lock:
        folder = row["folder_id"] and s.one("SELECT name FROM folders WHERE id=?",
                                            (row["folder_id"],))["name"]
        username = s.person(uid)["username"]
    h.send_page(mail.done_page(folder, s.settings().get("public") or
                               "the address in your email, up to the slash and the i",
                               username))


@route("GET", "/e/" + LINK, signed_in=False)
def email_page(h, code):
    h.send_page(mail.page("Is this your email address?", '<form method="post"><button>'
                          "Yes, this is my address</button></form>"))


@route("POST", "/e/" + LINK, signed_in=False)
def email_answer(h, code):
    h.form()
    s, sha = h.store, digest(tidy_code(code))
    with s.change():
        s.slow_down("link " + h.address(), most=20)
        row = s.one("SELECT * FROM email_checks WHERE code_hash=? AND created>?",
                    (sha, time.time() - 86400))
        if row:
            s.db.execute("UPDATE users SET email=NULL WHERE email=?", (row["email"],))
            s.db.execute("UPDATE users SET email=? WHERE id=?",
                         (row["email"], row["user_id"]))
            s.db.execute("DELETE FROM email_checks WHERE code_hash=?", (sha,))
    if not row:
        return gone(h)
    h.send_page(mail.page("Thank you", "<p>Invitations to this address go to your "
                          "Honey Bun account now.</p>"))


@route("POST", "/api/admin/person")
def admin_person(h):
    admin_only(h)
    b, s = h.body(), h.store
    with s.change():
        row = s.one("SELECT * FROM users WHERE username=?",
                    (str(b.get("username", "")).lower(),))
        if not row:
            raise ApiError(404, "There is nobody with that user name.")
        action = b.get("action")
        if action == "remove":
            last_admin_stays(s, row["id"])
            s.remove_user(row["id"])
        elif action == "new-password":
            password = new_code()
            s.set_password(row["id"], password)
            return {"password": password}
        elif action == "admin":
            s.db.execute("UPDATE users SET is_admin=1 WHERE id=?", (row["id"],))
        elif action == "not-admin":
            last_admin_stays(s, row["id"])
            s.db.execute("UPDATE users SET is_admin=0 WHERE id=?", (row["id"],))
        elif action == "space":
            gb = b.get("gb")
            if not isinstance(gb, (int, float)) or not 0 < gb <= 100000:
                raise ApiError(400, "Please type the space as a number of GB.")
            s.db.execute("UPDATE users SET space=? WHERE id=?",
                         (int(gb * GB), row["id"]))
        else:
            raise ApiError(400, "That was not understood.")
    return {}


# ---------- folders ----------
@route("GET", "/api/folders")
def list_folders(h):
    with h.store.lock:
        return h.store.overview(h.user["id"])


@route("GET", "/api/wait")
def wait(h):
    """Answers when something changed, or after WAIT_SECONDS."""
    end, s = time.time() + WAIT_SECONDS, h.store
    with s.changed:
        while not s.stopping:
            mark = s.mark(h.user["id"])
            left = end - time.time()
            if mark != h.query.get("mark") or left <= 0:
                return {"mark": mark}
            s.changed.wait(left)
    raise ApiError(503, "The server is stopping.")


@route("POST", "/api/folders")
def make_folder(h):
    name = names.check_name(text(h.body(), "name", 100, "a name"))
    s, uid = h.store, h.user["id"]
    with s.change():
        if any(names.key(r["name"]) == names.key(name) for r in
               s.q("SELECT name FROM folders WHERE owner=?", (uid,))):
            raise ApiError(409, "You already have a folder with that name.",
                           "exists")
        return {"id": s.add_folder(uid, name)}


@route("POST", r"/api/folders/(\d+)/rename")
def rename_folder(h, fid):
    name = names.check_name(text(h.body(), "name", 100, "a name"))
    s = h.store
    with s.change():
        s.access(h.user["id"], fid, "owner")
        if any(names.key(r["name"]) == names.key(name) and r["id"] != fid for r in
               s.q("SELECT id, name FROM folders WHERE owner=?", (h.user["id"],))):
            raise ApiError(409, "You already have a folder with that name.",
                           "exists")
        s.db.execute("UPDATE folders SET name=? WHERE id=?", (name, fid))
        s.bump(fid)
        s.log(fid, h.user["id"], "renamed the shared folder to", name)
    return {}


@route("DELETE", r"/api/folders/(\d+)")
def delete_folder(h, fid):
    """The owner deletes the folder for everybody."""
    with h.store.change():
        h.store.access(h.user["id"], fid, "owner")
        h.store.drop_folder(fid)
    return {}


@route("POST", r"/api/folders/(\d+)/share")
def share_folder(h, fid):
    b, s = h.body(), h.store
    role = b.get("role")
    if role not in ("edit", "view"):
        raise ApiError(400, "Please choose what the person may do.")
    with s.change():
        s.access(h.user["id"], fid, "owner")
        row = s.one("SELECT * FROM users WHERE username=?",
                    (str(b.get("username", "")).strip().lower(),))
        if not row:
            raise ApiError(404, "There is nobody with that user name.")
        if row["id"] == h.user["id"]:
            raise ApiError(400, "That is you. The folder is yours already.")
        there = s.one("SELECT 1 FROM members WHERE folder_id=? AND user_id=?",
                      (fid, row["id"]))
        if there:
            s.db.execute("UPDATE members SET role=? WHERE folder_id=? AND "
                         "user_id=?", (role, fid, row["id"]))
        else:
            s.db.execute("INSERT INTO members VALUES (?,?,?,0,?)",
                         (fid, row["id"], role, h.user["id"]))
            s.log(fid, h.user["id"], "shared the folder with", row["name"])
        s.bump(fid)
        settings, code = s.settings(), None
        if not there and row["email"] and settings.get("host"):
            code = s.add_invite(h.user["id"], False, row["email"], fid, role)
            folder = s.one("SELECT name FROM folders WHERE id=?", (fid,))["name"]
    if code:
        try:
            count_letters(h)
            send_invite(h, settings, row["email"], folder, role, code, fid)
        except ApiError:
            return {"sent": False}        # the invitation in the app is there
    return {"sent": bool(code)}


@route("POST", r"/api/folders/(\d+)/answer")
def answer_invitation(h, fid):
    yes, s, uid = h.body().get("yes") is True, h.store, h.user["id"]
    with s.change():
        if not s.one("SELECT 1 FROM members WHERE folder_id=? AND user_id=? AND "
                     "joined=0", (fid, uid)):
            raise ApiError(404, "That invitation is not there any more.")
        if yes:
            s.db.execute("UPDATE members SET joined=1 WHERE folder_id=? AND "
                         "user_id=?", (fid, uid))
            s.log(fid, uid, "joined", "the folder")
        else:
            s.db.execute("DELETE FROM members WHERE folder_id=? AND user_id=?",
                         (fid, uid))
        s.db.execute("DELETE FROM invites WHERE folder_id=? AND email=?",
                     (fid, h.user["email"]))
        s.bump(fid)
    return {}


@route("POST", r"/api/folders/(\d+)/remove-person")
def remove_person(h, fid):
    """The owner takes somebody out, or somebody leaves."""
    username, s = str(h.body().get("username", "")).lower(), h.store
    with s.change():
        myself = username == h.user["username"]
        folder = s.access(h.user["id"], fid, "view" if myself else "owner")
        row = s.one("SELECT u.id, u.name FROM users u JOIN members m ON "
                    "m.user_id=u.id WHERE u.username=? AND m.folder_id=?",
                    (username, fid))
        if not row:
            raise ApiError(404, "That person is not in the folder.")
        if row["id"] == folder["owner"]:
            raise ApiError(400, "The owner can't leave. You can delete the folder "
                                "instead.")
        s.db.execute("DELETE FROM members WHERE folder_id=? AND user_id=?",
                     (fid, row["id"]))
        s.db.execute("DELETE FROM invites WHERE folder_id=? AND email=(SELECT email "
                     "FROM users WHERE id=?)", (fid, row["id"]))
        s.bump(fid)
        s.log(fid, h.user["id"], "left" if myself else "took out",
              "the folder" if myself else row["name"])
    return {}


@route("GET", r"/api/folders/(\d+)/activity")
def folder_activity(h, fid):
    after = int(h.number_arg("after"))
    with h.store.lock:
        h.store.access(h.user["id"], fid)
        rows = h.store.q("SELECT * FROM activity WHERE folder_id=? AND id>? ORDER "
                         "BY id DESC LIMIT 200", (fid, after))
        return {"activity": [
            {"id": r["id"], "who": r["who"], "action": r["action"],
             "item": r["item"], "at": r["at"], "you": r["user_id"] == h.user["id"]}
            for r in rows]}


# ---------- files ----------
@route("GET", r"/api/folders/(\d+)/files")
def list_files(h, fid):
    with h.store.lock:
        f = h.store.access(h.user["id"], fid)
        return {"seq": f["seq"], "role": f["role"], "files": [
            h.store.entry_json(r) for r in
            h.store.q("SELECT * FROM files WHERE folder_id=? ORDER BY key", (fid,))]}


@route("GET", r"/api/folders/(\d+)/file")
def get_file(h, fid):
    path = h.path_arg()
    with h.store.lock:
        h.store.access(h.user["id"], fid)
        row = h.store.entry(fid, path)
    if not row or row["kind"] != "file":
        raise ApiError(404, "That file is not there any more.", "no-file")
    h.send_blob(row["sha"], row["size"], row["path"].split("/")[-1])


@route("GET", r"/api/folders/(\d+)/room")
def room(h, fid):
    """Asked before a big file is sent: would it be taken?"""
    path, s = h.path_arg(), h.store
    with s.lock:
        folder, row = s.access(h.user["id"], fid, "edit"), s.entry(fid, path)
        if int(h.number_arg("base")) != (row["rev"] if row else 0):
            raise ApiError(409, "Somebody else changed that file first.", "conflict")
        s.check_room(folder, int(h.number_arg("size")), row["size"] if row else 0)
    return {}


@route("POST", r"/api/folders/(\d+)/ticket")
def ticket(h, fid):
    """A link for one file that works for an hour. A browser can't send the
    secret of the session when it opens a link."""
    path, s = names.check_path(h.body().get("path")), h.store
    with s.lock:
        s.access(h.user["id"], fid)
        if not s.entry(fid, path):
            raise ApiError(404, "That file is not there any more.", "no-file")
        now = time.time()
        s.tickets = {k: v for k, v in s.tickets.items() if v[3] > now}
        code = secrets.token_urlsafe(24)
        s.tickets[code] = (h.user["id"], fid, path, now + 3600)
    return {"ticket": code}


@route("GET", r"/d/([A-Za-z0-9_-]{32})", signed_in=False)
def ticket_file(h, code):
    s = h.store
    with s.lock:
        uid, fid, path, end = s.tickets.get(code, (0, 0, "", 0))
        if end < time.time():
            raise ApiError(404, "This link is too old. Please go back and open the file "
                                "again.")
        s.access(uid, fid)                 # they may have been taken out since
        row = s.entry(fid, path)
    if not row or row["kind"] != "file":
        raise ApiError(404, "That file is not there any more.", "no-file")
    h.send_blob(row["sha"], row["size"], row["path"].split("/")[-1])


@route("PUT", r"/api/folders/(\d+)/file")
def put_file(h, fid):
    path, s = h.path_arg(), h.store
    base, mtime = int(h.number_arg("base")), h.number_arg("mtime")
    size, said = h.body_left, h.headers.get("X-Sha256", "").lower()
    if said != "none" and not re.fullmatch("[0-9a-f]{64}", said):
        raise ApiError(400, "The check number of the file is missing.")
    if h.headers.get("Content-Length") is None:
        raise ApiError(411, "The size must be sent first.")
    with s.lock:
        folder = s.access(h.user["id"], fid, "edit")
        row = s.entry(fid, path)
        if base != (row["rev"] if row else 0):
            raise ApiError(409, "Somebody else changed that file first.", "conflict")
        s.check_room(folder, size, row["size"] if row else 0)
    if shutil.disk_usage(s.folder).free - size < s.reserve:
        raise ApiError(507, "The server's disk is almost full. Please tell the "
                            "person who runs it.", "full")
    tmp, seen = os.path.join(s.incoming, secrets.token_hex(16)), hashlib.sha256()
    try:
        with open(tmp, "xb") as f:
            while h.body_left:
                chunk = h.rfile.read(min(1 << 20, h.body_left))
                if not chunk:
                    raise ConnectionError("The connection was cut.")
                h.body_left -= len(chunk)
                seen.update(chunk)
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        if said == "none":          # a phone's browser can't work it out itself
            said = seen.hexdigest()
        if seen.hexdigest() != said:
            raise ApiError(422, "The file changed while it was being sent.",
                           "changed")
        with s.change():
            # Things may have changed during a long upload, so look again.
            folder = s.access(h.user["id"], fid, "edit")
            row = s.entry(fid, path)
            s.check_room(folder, size, row["size"] if row else 0)
            rev = s.put(fid, path, size, said, mtime, h.user["id"], base)
            os.makedirs(os.path.dirname(s.blob(said)), mode=0o700, exist_ok=True)
            os.replace(tmp, s.blob(said))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"rev": rev}


@route("POST", r"/api/folders/(\d+)/copy")
def copy_file(h, fid):
    """A file whose contents this folder already has, so nothing is sent
    twice after somebody moves or renames it."""
    b, s = h.body(), h.store
    path, sha = names.check_path(b.get("path")), str(b.get("sha256", ""))
    base, mtime = b.get("base", 0), b.get("mtime", 0)
    if not isinstance(base, int) or not isinstance(mtime, (int, float)):
        raise ApiError(400, "That was not understood.")
    with s.change():
        folder = s.access(h.user["id"], fid, "edit")
        have = s.one("SELECT size FROM files WHERE folder_id=? AND sha=? UNION ALL "
                     "SELECT size FROM versions WHERE folder_id=? AND sha=?",
                     (fid, sha, fid, sha))
        if not have or not re.fullmatch("[0-9a-f]{64}", sha):
            raise ApiError(404, "The folder does not have that file.", "no-file")
        row = s.entry(fid, path)
        s.check_room(folder, have["size"], row["size"] if row else 0)
        return {"rev": s.put(fid, path, have["size"], sha, mtime, h.user["id"],
                             base)}


@route("POST", r"/api/folders/(\d+)/make-dir")
def make_dir(h, fid):
    path, s = names.check_path(h.body().get("path")), h.store
    with s.change():
        s.access(h.user["id"], fid, "edit")
        path = s.make_parents(fid, path, h.user["id"])
        row = s.entry(fid, path)
        if row:
            raise ApiError(409, "There is something with that name already.",
                           "conflict")
        s.room_for_entries(fid, 1)
        rev = s.write(fid, path, "dir", 0, "", 0, h.user["id"])
        s.log(fid, h.user["id"], "made the folder", path)
        return {"rev": rev}


@route("POST", r"/api/folders/(\d+)/delete")
def delete_file(h, fid):
    """With base, only if nobody changed it since. A folder is deleted with
    everything in it, unless only_empty is asked for."""
    b, s, uid = h.body(), h.store, h.user["id"]
    path = names.check_path(b.get("path"))
    with s.change():
        s.access(uid, fid, "edit")
        row = s.entry(fid, path)
        if not row:
            raise ApiError(404, "That is not there any more.", "no-file")
        if "base" in b and b["base"] != row["rev"]:
            raise ApiError(409, "Somebody else changed that file first.", "conflict")
        inside = s.under(fid, path) if row["kind"] == "dir" else []
        if inside and b.get("only_empty"):
            raise ApiError(409, "That folder is not empty.", "conflict")
        for r in [*inside, row]:
            s.keep_version(r, uid, "deleted")
            s.db.execute("DELETE FROM files WHERE folder_id=? AND key=?",
                         (fid, r["key"]))
        s.bump(fid)
        s.log(fid, uid, "deleted", row["path"])
    return {}


@route("POST", r"/api/folders/(\d+)/move")
def move_file(h, fid):
    b, s, uid = h.body(), h.store, h.user["id"]
    old, new = names.check_path(b.get("path")), names.check_path(b.get("to"))
    with s.change():
        s.access(uid, fid, "edit")
        row = s.entry(fid, old)
        if not row:
            raise ApiError(404, "That is not there any more.", "no-file")
        if names.key(new).startswith(row["key"] + "/"):
            raise ApiError(400, "A folder can't be moved into itself.")
        new = s.make_parents(fid, new, uid)
        there = s.entry(fid, new)
        if there and there["key"] != row["key"]:
            raise ApiError(409, "There is something with that name already.",
                           "conflict")
        rows = [row, *(s.under(fid, old) if row["kind"] == "dir" else [])]
        for r in rows:
            s.db.execute("DELETE FROM files WHERE folder_id=? AND key=?",
                         (fid, r["key"]))
        for r in rows:
            path = names.check_path(new + r["path"][len(row["path"]):])
            s.write(fid, path, r["kind"], r["size"], r["sha"], r["mtime"], uid)
        # Earlier versions go along with their file.
        for r in rows:
            if r["kind"] == "file":
                s.db.execute("UPDATE versions SET path=? WHERE folder_id=? AND "
                             "path=? AND reason='replaced'",
                             (new + r["path"][len(row["path"]):], fid, r["path"]))
        s.log(fid, uid, f"moved {row['path']} to", new)
    return {}


# ---------- deleted files and earlier versions ----------
def version_json(s, r):
    return {"id": r["id"], "path": r["path"], "size": r["size"],
            "by": s.person(r["by_id"])["name"], "at": r["at"],
            "gone_by": s.person(r["gone_by"])["name"], "gone_at": r["gone_at"]}


@route("GET", r"/api/folders/(\d+)/deleted")
def deleted_files(h, fid):
    with h.store.lock:
        h.store.access(h.user["id"], fid)
        return {"files": [version_json(h.store, r) for r in h.store.q(
            "SELECT * FROM versions WHERE folder_id=? AND reason='deleted' ORDER "
            "BY id DESC LIMIT 1000", (fid,))]}


@route("GET", r"/api/folders/(\d+)/versions")
def file_versions(h, fid):
    path = h.path_arg()
    with h.store.lock:
        h.store.access(h.user["id"], fid)
        return {"files": [version_json(h.store, r) for r in h.store.q(
            "SELECT * FROM versions WHERE folder_id=? AND reason='replaced' ORDER "
            "BY id DESC", (fid,)) if names.key(r["path"]) == names.key(path)]}


@route("POST", r"/api/folders/(\d+)/restore")
def restore(h, fid):
    s, vid = h.store, h.body().get("id")
    if not isinstance(vid, int):
        raise ApiError(400, "That was not understood.")
    with s.change():
        folder = s.access(h.user["id"], fid, "edit")
        v = s.one("SELECT * FROM versions WHERE id=? AND folder_id=?", (vid, fid))
        if not v:
            raise ApiError(404, "That is not kept any more.", "no-file")
        path, row = v["path"], s.entry(fid, v["path"])
        if v["reason"] == "deleted" and row:     # the name is in use again
            stem, dot, end = path.rpartition(".")
            if not dot or "/" in end or not stem or stem.endswith("/"):
                stem, dot, end = path, "", ""
            n, row = 1, True
            while row:
                extra = " (restored)" if n == 1 else f" (restored {n})"
                path = stem + extra + dot + end
                row, n = s.entry(fid, path), n + 1
        s.check_room(folder, v["size"], row["size"] if row else 0)
        s.put(fid, path, v["size"], v["sha"], v["mtime"], h.user["id"],
              row["rev"] if row else 0)
        if v["reason"] == "deleted":
            s.db.execute("DELETE FROM versions WHERE id=?", (vid,))
    return {"path": path}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def handle_error(self, request, client_address):
        pass          # somebody hung up


def make_server(host, port, folder, behind_proxy=False, quiet=True, **limits):
    store = Store(folder, **limits)
    handler = type("HoneyBunHandler", (Handler,),
                   {"store": store, "behind_proxy": behind_proxy, "quiet": quiet})
    httpd = Server((host, port), handler)
    httpd.store = store
    return httpd


def main():
    p = argparse.ArgumentParser(description="The Honey Bun server")
    p.add_argument("--host", default="127.0.0.1",
                   help="use 0.0.0.0 so that other computers can reach it")
    p.add_argument("--port", type=int, default=8490)
    p.add_argument("--data", default=os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
        "honey-bun-server"))
    p.add_argument("--space-gb", type=float, default=10,
                   help="space for each new person")
    p.add_argument("--max-file-gb", type=float, default=20)
    p.add_argument("--reserve-gb", type=float, default=5,
                   help="how much of the disk always stays free")
    p.add_argument("--behind-proxy", action="store_true",
                   help="only when a web server like nginx passes requests on")
    p.add_argument("--quiet", action="store_true")
    a = p.parse_args()
    httpd = make_server(a.host, a.port, a.data, a.behind_proxy, a.quiet,
                        space=int(a.space_gb * GB), reserve=int(a.reserve_gb * GB),
                        max_file=int(a.max_file_gb * GB))

    def stop(*_):
        threading.Thread(target=httpd.shutdown, daemon=True).start()
    ask = os.path.join(a.data, "stop-please")     # how the app stops its server
    if os.path.exists(ask):
        os.unlink(ask)

    def chores():
        cleaned = 0
        while True:
            if time.time() - cleaned > 86400:
                cleaned = time.time()
                try:
                    httpd.store.clean()
                except (sqlite3.Error, OSError) as e:
                    sys.stderr.write(f"Cleaning up did not work: {e}\n")
            if os.path.exists(ask):
                os.unlink(ask)
                return stop()
            time.sleep(1)
    threading.Thread(target=chores, daemon=True).start()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"Honey Bun server {VERSION} at http://{a.host}:{a.port}/", flush=True)
    if os.path.exists(httpd.store.setup_file):
        print(f"The code for the first account is in {httpd.store.setup_file}",
              flush=True)
    httpd.serve_forever()
    httpd.server_close()
    httpd.store.close()


if __name__ == "__main__":
    main()
