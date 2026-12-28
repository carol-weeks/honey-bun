"""Keeps the Family Sharing folder on this computer the same as on the server.

Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.

For every file there are three facts: what is on this computer, what is on the
server, and what both had the last time they were the same. From those three it
is clear who changed what. The rules that matter most:

- Nothing is ever lost. What the server deleted goes into the "kept" folder on
  this computer. What this computer deleted stays on the server for 30 days.
- When two people changed the same file, both files stay.
- A shared folder that is gone from this computer (a disk that is not there,
  for example) is never taken as "delete everything".
"""
import json
import os
import shutil
import sqlite3
import stat
import threading
import time
from datetime import datetime

from . import names
from .api import Changed, Offline, Refused, file_sha

SETTLE = 2.0            # a file changed this recently may still be being written
LOOK_EVERY = 10         # seconds between looks at the folder on this computer
MANY = 10               # deleting more than this, and most of a folder: ask

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
  id INTEGER PRIMARY KEY, local TEXT NOT NULL, title TEXT NOT NULL,
  wanted INTEGER NOT NULL DEFAULT 1, seq INTEGER NOT NULL DEFAULT -1,
  news INTEGER NOT NULL DEFAULT -1);
CREATE TABLE IF NOT EXISTS known (
  folder INTEGER NOT NULL, path TEXT NOT NULL, kind TEXT NOT NULL,
  sha TEXT NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL,
  rev INTEGER NOT NULL, PRIMARY KEY (folder, path));
"""


class Later(Exception):
    """This file has to wait for the next round."""


class Sync:
    def __init__(self, client, root, data, my_name, on_status=None, on_news=None):
        self.client, self.root, self.my_name = client, root, my_name
        self.on_status = on_status or (lambda words, busy: None)
        self.on_news = on_news or (lambda items: None)
        self.kept = os.path.join(data, "kept")
        os.makedirs(self.kept, exist_ok=True)
        os.makedirs(root, exist_ok=True)
        self.lock = threading.RLock()       # one round at a time
        self.hashes = {}        # (folder, path) -> (size, mtime, sha)
        self.db = sqlite3.connect(os.path.join(data, "sync.db"),
                                  check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.problems = []
        self.asking = {}        # folder id -> how many deletions to say yes to
        self.said_yes = set()
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.threads = []
        self.overview = None

    # ---------- small helpers ----------
    def q(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def run(self, sql, *args):
        self.db.execute(sql, args)
        self.db.commit()

    def folder_path(self, row):
        return os.path.join(self.root, row["local"])

    def local_folder(self, fid):
        """Where a shared folder is on this computer, or None."""
        rows = self.q("SELECT * FROM folders WHERE id=? AND wanted=1", fid)
        path = self.folder_path(rows[0]) if rows else None
        return path if path and os.path.isdir(path) else None

    def is_wanted(self, fid):
        rows = self.q("SELECT wanted FROM folders WHERE id=?", fid)
        return not rows or bool(rows[0]["wanted"])

    def set_wanted(self, fid, wanted):
        """Stop or start keeping a shared folder here. No file is deleted."""
        self.run("UPDATE folders SET wanted=?, seq=-1 WHERE id=?", int(wanted), fid)
        self.wake.set()

    def problem(self, words):
        if words not in self.problems:
            self.problems.append(words)

    def keep(self, path, title):
        """Moves something out of the shared folder, but never deletes it."""
        day = os.path.join(self.kept, datetime.now().strftime("%Y-%m-%d"), title)
        os.makedirs(day, exist_ok=True)
        base = target = os.path.join(day, os.path.basename(path))
        n = 2
        while os.path.lexists(target):
            stem, end = os.path.splitext(base)
            target, n = f"{stem} ({n}){end}", n + 1
        shutil.move(path, target)
        return target

    def clean_kept(self, days=30):
        """Days older than that are forgotten, as on the server."""
        for day in os.listdir(self.kept):
            try:
                age = datetime.now() - datetime.strptime(day, "%Y-%m-%d")
            except ValueError:
                continue
            if age.days > days:
                shutil.rmtree(os.path.join(self.kept, day), ignore_errors=True)

    # ---------- which shared folders are here ----------
    def read_marker(self, path):
        try:
            with open(os.path.join(path, names.MARKER), encoding="utf-8") as f:
                data = json.load(f)
            return data["id"] if data.get("server") == self.client.address else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def write_marker(self, path, fid):
        with open(os.path.join(path, names.MARKER), "w", encoding="utf-8") as f:
            json.dump({"server": self.client.address, "id": fid, "about":
                       "Family Sharing uses this file to know the folder. "
                       "Please leave it here."}, f)

    def free_name(self, name, other=""):
        """A folder name that nothing here uses yet."""
        used = {names.key(n) for n in os.listdir(self.root)} | {
            names.key(r["local"]) for r in self.q("SELECT local FROM folders")}
        tries = [name] + ([f"{name} ({other})"] if other else [])
        n = 2
        while True:
            for t in tries:
                if names.key(t) not in used:
                    return t
            tries, n = [f"{name} ({n})"], n + 1

    def match_folders(self, folders):
        """Pairs the shared folders with the folders on this computer."""
        there = {f["id"]: f for f in folders}
        dirs = {}
        for name in sorted(os.listdir(self.root)):
            full = os.path.join(self.root, name)
            if os.path.islink(full) or names.ignored(name):
                continue
            if os.path.isdir(full):
                dirs[name] = self.read_marker(full)
            elif os.path.isfile(full):
                self.problem(f"{name} is not in a shared folder, so nobody else "
                             "gets it. Move it into one of the folders, such as "
                             "My Files.")
        rows = {r["id"]: r for r in self.q("SELECT * FROM folders")}

        # Renamed on this computer: the marker inside says which one it was.
        for fid, row in rows.items():
            if row["local"] not in dirs:
                for name, marked in dirs.items():
                    if marked == fid and not any(r["local"] == name
                                                 for r in rows.values()):
                        self.run("UPDATE folders SET local=? WHERE id=?", name, fid)
                        f = there.get(fid)
                        if f and f["yours"]:
                            try:
                                self.client.post(f"/api/folders/{fid}/rename",
                                                 name=names.check_name(name))
                                self.run("UPDATE folders SET title=? WHERE id=?",
                                         name, fid)
                                f["name"] = name
                            except (Refused, names.BadName) as e:
                                self.problem(f"{name}: {e}")
                        break
        rows = {r["id"]: r for r in self.q("SELECT * FROM folders")}

        # Not shared with this person any more.
        for fid, row in rows.items():
            if fid not in there:
                path = self.folder_path(row)
                if os.path.isdir(path) and row["wanted"]:
                    self.keep(path, "Folders")
                    self.on_news([f"The folder {row['title']} is not shared with "
                                  "you any more. Your copy of it is with the kept "
                                  "files."])
                    dirs.pop(row["local"], None)
                self.run("DELETE FROM known WHERE folder=?", fid)
                self.run("DELETE FROM folders WHERE id=?", fid)
        mine = {names.key(r["local"]) for r in self.q("SELECT local FROM folders")}

        # New on this computer: make it on the server, for this person only.
        for name in dirs:
            if names.key(name) in mine:
                continue
            marked = dirs[name]
            if marked not in there and os.path.exists(
                    os.path.join(self.root, name, names.MARKER)):
                self.problem(f"The folder {name} belongs to another Family Sharing "
                             "account or server, so it is left alone.")
                continue
            same = [f for f in folders if f["id"] == marked and marked not in rows
                    ] or [f for f in folders if f["yours"] and f["id"] not in rows
                          and names.key(f["name"]) == names.key(name)]
            try:
                if same:
                    fid, title = same[0]["id"], same[0]["name"]
                else:
                    title = names.check_name(name)
                    fid = self.client.post("/api/folders", name=title)["id"]
                    f = {"id": fid, "name": title, "seq": 0, "role": "owner",
                         "yours": True, "owner": {"name": self.my_name}}
                    folders.append(f)
                    there[fid] = f
            except (Refused, names.BadName) as e:
                self.problem(f"The folder {name} is only on this computer. {e}")
                continue
            self.write_marker(os.path.join(self.root, name), fid)
            self.run("INSERT INTO folders (id,local,title) VALUES (?,?,?)",
                     fid, name, title)

        # New on the server, or renamed there.
        rows = {r["id"]: r for r in self.q("SELECT * FROM folders")}
        for f in folders:
            title, row = names.check_name(f["name"]), rows.get(f["id"])
            if not row:
                local = self.free_name(title, "" if f["yours"] else
                                       self.safe(f["owner"]["name"]))
                self.run("INSERT INTO folders (id,local,title) VALUES (?,?,?)",
                         f["id"], local, title)
            elif row["title"] != title:
                old = self.folder_path(row)
                local = row["local"]
                if os.path.isdir(old):
                    if names.key(title) != names.key(local):
                        local = self.free_name(title)
                    else:
                        local = title
                    try:
                        os.rename(old, os.path.join(self.root, local))
                    except OSError:
                        continue        # in use on Windows; next time
                self.run("UPDATE folders SET title=?, local=? WHERE id=?",
                         title, local, f["id"])

    @staticmethod
    def safe(name):
        try:
            return names.check_name(name)
        except names.BadName:
            return "shared"

    # ---------- what is on this computer ----------
    def scan(self, base, title):
        """{path: (real path, kind, size, mtime_ns)}, and the names left out."""
        found, left_out = {}, set()

        def look(folder, start):
            for e in sorted(os.scandir(folder), key=lambda e: e.name):
                if names.ignored(e.name):
                    if e.name.endswith(names.PART) and e.is_file() and (
                            e.stat().st_mtime < time.time() - 86400):
                        os.unlink(e.path)       # left by a sudden stop
                    continue
                try:
                    path = start + names.check_name(e.name)
                    names.check_path(path)
                    if e.is_symlink() or (hasattr(e, "is_junction")
                                          and e.is_junction()):
                        raise names.BadName("Links to other places are not shared.")
                    s = e.stat(follow_symlinks=False)
                    if not (stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode)):
                        raise names.BadName("That is not an ordinary file.")
                    if names.key(path) in keys:
                        raise names.BadName("Another file here has the same name, "
                                            "apart from capital letters.")
                except names.BadName as err:
                    left_out.add(start + e.name)
                    self.problem(f"{e.name} in {title} is not shared. {err}")
                    continue
                keys.add(names.key(path))
                if stat.S_ISDIR(s.st_mode):
                    found[path] = (e.path, "dir", 0, 0)
                    look(e.path, path + "/")
                else:
                    found[path] = (e.path, "file", s.st_size, s.st_mtime_ns)
        keys = set()
        look(base, "")
        return found, left_out

    def target(self, base, path):
        """The real place for a path from the server. It can never be outside
        the shared folder, whatever the server says."""
        parts, here = names.check_path(path).split("/"), base
        for i, part in enumerate(parts):
            if names.ignored(part):
                raise names.BadName("That name is kept for the system.")
            here = os.path.join(here, part)
            if os.path.islink(here):
                raise names.BadName("There is a link to another place in the way.")
            if i < len(parts) - 1:
                if os.path.lexists(here) and not os.path.isdir(here):
                    raise Later
                os.makedirs(here, exist_ok=True)
        return here

    # ---------- one shared folder ----------
    def remember(self, fid, path, kind, sha, size, mtime, rev):
        self.run("INSERT OR REPLACE INTO known VALUES (?,?,?,?,?,?,?)",
                 fid, path, kind, sha, size, mtime, rev)

    def forget(self, fid, path):
        self.run("DELETE FROM known WHERE folder=? AND path=?", fid, path)

    def sync_folder(self, f):
        """Returns True when everything is the same on both sides."""
        fid = f["id"]
        row = self.q("SELECT * FROM folders WHERE id=?", fid)[0]
        if not row["wanted"]:
            return True
        base, title = self.folder_path(row), row["title"]
        if self.read_marker(base) != fid:
            # Not here (yet), or not the folder it was: start afresh, so that
            # missing files come back and are not deleted for everybody.
            os.makedirs(base, exist_ok=True)
            self.run("DELETE FROM known WHERE folder=?", fid)
            self.run("UPDATE folders SET seq=-1 WHERE id=?", fid)
            self.write_marker(base, fid)
        known = {r["path"]: r for r in
                 self.q("SELECT * FROM known WHERE folder=?", fid)}
        here, left_out = self.scan(base, title)
        row = self.q("SELECT * FROM folders WHERE id=?", fid)[0]

        def touched(path):
            k, h = known.get(path), here.get(path)
            if not k or not h:
                return bool(k) != bool(h)
            return h[1] != k["kind"] or (h[1] == "file" and
                                         (h[2], h[3]) != (k["size"], k["mtime"]))
        if row["seq"] == f["seq"] and not any(map(touched, {**known, **here})):
            return True

        listing = self.client.get(f"/api/folders/{fid}/files")
        may_edit = listing["role"] != "view"
        there = {}
        for r in listing["files"]:
            try:
                there[names.check_path(r["path"])] = r
            except names.BadName as e:
                self.problem(f"One file in {title} can't be stored here. {e}")

        gone = [p for p in known if p not in here and p in there
                and known[p]["kind"] == "file"]
        files = sum(1 for k in known.values() if k["kind"] == "file")
        hold = (may_edit and len(gone) > MANY and len(gone) * 2 > files
                and fid not in self.said_yes)
        if hold:
            self.asking[fid] = (title, len(gone))
        else:
            self.asking.pop(fid, None)

        done, clean = 0, True
        paths = set(known) | set(here) | set(there)

        there_keys = {names.key(p) for p in there}

        def order(path):
            """What was deleted here goes first. What was deleted on the server
            goes last, because a moved file can then be copied on this computer
            and need not be downloaded again. The deepest go first."""
            deep = -path.count("/")
            if path in known and path not in here:
                return (0, deep, path)
            if path in known and path not in there:
                return (0 if names.key(path) in there_keys else 2, deep, path)
            return (1, 0, path)
        for path in sorted(paths, key=order):
            if self.stopping.is_set():
                return False
            if path in left_out or any(path.startswith(x + "/") for x in left_out):
                continue
            k, h, r = known.get(path), here.get(path), there.get(path)
            if k and h and r and r["rev"] == k["rev"] and not touched(path):
                continue
            try:
                if hold and k and r and not h:
                    clean = False
                    continue
                self.on_status(f"Working on {path.split('/')[-1]} in {title}.", True)
                done += self.one(fid, title, base, path, k, h, r, may_edit)
            except (Later, Changed):
                clean = False
            except names.BadName as e:
                self.problem(f"{path} in {title}: {e}")
            except Refused as e:
                clean = False
                if e.code in ("no-folder", "sign-in") or e.status in (429, 503):
                    raise
                if e.code not in ("conflict", "no-file", "changed"):
                    self.problem(f"{path} in {title}: {e}")
            except Offline:
                raise
            except OSError as e:
                clean = False
                self.problem(f"{path} in {title}: "
                             f"{e.strerror or 'it could not be read or saved'}.")
        self.said_yes.discard(fid)
        if clean:
            self.run("UPDATE folders SET seq=? WHERE id=?", listing["seq"], fid)
        return clean and not done

    def one(self, fid, title, base, path, k, h, r, may_edit):
        """Puts one path right. k: known, h: here, r: on the server (remote).
        Returns 1, or 0 when there is nothing to do but tell the person."""
        api = f"/api/folders/{fid}"
        r_new = r is not None and (k is None or r["rev"] != k["rev"])
        r_sha = r["sha256"] if r else None

        # A file on one side and a folder on the other.
        if h and r and h[1] != r["kind"]:
            if k and not r_new and may_edit:       # changed on this computer
                self.client.post(api + "/delete", path=path, base=r["rev"],
                                 only_empty=True)
                self.forget(fid, path)
            elif h[1] == "file":
                self.set_aside(h[0])
                self.forget(fid, path)
            else:
                self.keep(h[0], title)
                self.forget(fid, path)
            raise Later

        if h and h[1] == "file":
            same_stat = (k is not None and k["kind"] == "file"
                         and (h[2], h[3]) == (k["size"], k["mtime"]))
            if same_stat:
                sha = k["sha"]
            else:
                if abs(time.time() - h[3] / 1e9) < SETTLE:
                    raise Later
                sha = self.sha_of(fid, path, h)
            h_new = k is None or sha != k["sha"]
        else:
            sha, h_new = "", h is not None and k is None

        if h and r:
            if h[1] == "dir" or sha == r_sha:
                self.remember(fid, path, h[1], sha, h[2], h[3], r["rev"])
            elif h_new and r_new:                  # both changed it
                if not may_edit:
                    self.keep(h[0], title)
                    self.problem(f"You changed {path} in {title}, but you may only "
                                 "look at that folder. Your copy is with the kept "
                                 "files.")
                else:
                    copy = self.set_aside(h[0])
                    self.on_news([f"You and somebody else both changed {path} in "
                                  f"{title}. Both are kept. Yours is called {copy}."])
                self.fetch(fid, base, path, r, None)
            elif r_new:
                self.fetch(fid, base, path, r, h)
            elif may_edit:
                self.send(fid, path, h, sha, r["rev"])
            else:
                self.problem(f"You changed {path} in {title}, but you may only look "
                             "at that folder. Your change stays on this computer.")
                return 0
        elif h:                                    # not on the server
            if k and not h_new:                    # deleted there
                if h[1] == "dir":
                    self.drop_dir(h[0])
                else:
                    self.keep(h[0], title)
                self.forget(fid, path)
            elif not may_edit:
                self.problem(f"{path} is only on this computer, because you may only "
                             f"look at {title}.")
                return 0
            elif h[1] == "dir":
                rev = self.client.post(api + "/make-dir", path=path)["rev"]
                self.remember(fid, path, "dir", "", 0, 0, rev)
            else:
                self.send(fid, path, h, sha, 0)
        elif r:                                    # not on this computer
            if k and not r_new and may_edit:       # deleted here
                self.client.post(api + "/delete", path=path, base=r["rev"],
                                 only_empty=True)
                self.forget(fid, path)
            elif r["kind"] == "dir":
                os.makedirs(self.target(base, path), exist_ok=True)
                self.remember(fid, path, "dir", "", 0, 0, r["rev"])
            else:
                self.fetch(fid, base, path, r, None)
        else:
            self.forget(fid, path)
        return 1

    def sha_of(self, fid, path, h):
        """The check number of a file here, read again only when it changed."""
        seen = self.hashes.get((fid, path))
        if seen and seen[:2] == (h[2], h[3]):
            return seen[2]
        sha = file_sha(h[0])
        now = os.stat(h[0])
        if (now.st_size, now.st_mtime_ns) != (h[2], h[3]):
            raise Later
        self.hashes[(fid, path)] = (h[2], h[3], sha)
        return sha

    def drop_dir(self, path):
        """Removes a folder that is empty, apart from the system's own files."""
        inside = os.listdir(path)
        if any(not names.ignored(n) for n in inside):
            raise Later
        for n in inside:
            full = os.path.join(path, n)
            if os.path.isdir(full):
                raise Later
            os.unlink(full)
        os.rmdir(path)

    def set_aside(self, path):
        """Renames a file, so both people's work stays. Returns the new name."""
        folder, name = os.path.split(path)
        stem, end = os.path.splitext(name)
        day = datetime.now().strftime("%Y-%m-%d")
        n = 1
        while True:
            extra = f" ({self.safe(self.my_name)}'s copy {day}" + (
                f" {n})" if n > 1 else ")")
            new = stem[:150] + extra + end
            if not os.path.lexists(os.path.join(folder, new)):
                os.rename(path, os.path.join(folder, new))
                return new
            n += 1

    def send(self, fid, path, h, sha, base_rev):
        have = self.q("SELECT 1 FROM known WHERE folder=? AND sha=?", fid, sha)
        if have or base_rev == 0:      # it may only have been moved
            try:
                rev = self.client.post(f"/api/folders/{fid}/copy", path=path,
                                       sha256=sha, base=base_rev,
                                       mtime=h[3] / 1e9)["rev"]
                self.remember(fid, path, "file", sha, h[2], h[3], rev)
                return
            except Refused as e:
                if e.code != "no-file":
                    raise
        rev, sha, size, mtime = self.client.upload(fid, path, h[0], base_rev, sha)
        self.remember(fid, path, "file", sha, size, mtime, rev)

    def fetch(self, fid, base, path, r, h):
        """Brings a file here. h is what may be replaced, if anything."""
        target = self.target(base, path)
        part = os.path.join(os.path.dirname(target),
                            f".{r['rev']}-{fid}{names.PART}")
        try:
            if not self.copy_here(fid, base, r["sha256"], part):
                free = shutil.disk_usage(base).free
                if r["size"] + 500_000_000 > free:
                    self.problem(f"There is not enough room on this computer for "
                                 f"{path}.")
                    raise Later
                with open(part, "wb") as f:
                    if self.client.download(fid, path, f) != r["sha256"]:
                        raise Later           # it changed meanwhile
                    f.flush()
                    os.fsync(f.fileno())
            os.utime(part, (time.time(), r["mtime"]))
            if h:
                now = os.stat(target)
                if (now.st_size, now.st_mtime_ns) != (h[2], h[3]):
                    raise Later
            elif os.path.lexists(target):
                raise Later
            os.replace(part, target)
        finally:
            if os.path.exists(part):
                os.unlink(part)
        s = os.stat(target)
        self.remember(fid, path, "file", r["sha256"], s.st_size, s.st_mtime_ns,
                      r["rev"])

    def copy_here(self, fid, base, sha, part):
        """The same contents may be here already, under another name."""
        for k in self.q("SELECT path FROM known WHERE folder=? AND sha=?", fid, sha):
            source = os.path.join(base, *k["path"].split("/"))
            try:
                if os.path.isfile(source) and not os.path.islink(source):
                    shutil.copyfile(source, part)
                    if file_sha(part) == sha:
                        return True
            except OSError:
                pass
        return False

    # ---------- everything ----------
    def tell_news(self, folders):
        """What other people did since the last time, in a few words."""
        items = []
        for f in folders:
            row = self.q("SELECT news FROM folders WHERE id=?", f["id"])
            if not row or len(f.get("people", [])) < 2:
                continue
            last = row[0]["news"]
            got = self.client.get(f"/api/folders/{f['id']}/activity",
                                  after=max(last, 0))["activity"]
            if got:
                self.run("UPDATE folders SET news=? WHERE id=?", got[0]["id"], f["id"])
            if last < 0:
                if not got:
                    self.run("UPDATE folders SET news=0 WHERE id=?", f["id"])
                continue
            groups = {}
            for a in reversed(got):
                if not a["you"]:
                    groups.setdefault((a["who"], a["action"]), []).append(a["item"])
            for (who, action), what in groups.items():
                if len(what) == 1 or action not in ("added", "changed", "deleted",
                                                    "made the folder"):
                    items += [f"{who} {action} {w}, in {f['name']}." for w in what]
                else:
                    items.append(f"{who} {action} {len(what)} "
                                 f"{'folders' if 'made' in action else 'files'}, in "
                                 f"{f['name']}.".replace("made the folder", "made"))
        if items:
            self.on_news(items)

    def round(self):
        """Looks at everything once. True when there is nothing left to do."""
        with self.lock:
            self.problems = []
            self.overview = self.client.get("/api/folders")
            folders = list(self.overview["folders"])
            self.match_folders(folders)
            clean = True
            for f in folders:
                try:
                    if not self.sync_folder(f):
                        clean = False
                except Refused as e:
                    if e.code != "no-folder":
                        raise
                    clean = False
            self.tell_news(folders)
            for fid in list(self.asking):
                if fid not in {f["id"] for f in folders}:
                    del self.asking[fid]
            return clean

    def status(self, clean):
        if self.asking:
            return "Waiting for your answer about deleted files."
        if self.problems:
            n = len(self.problems)
            return (f"{n} thing{' needs' if n == 1 else 's need'} your attention. "
                    "Everything else is up to date." if clean else
                    f"Still working. {n} thing{' needs' if n == 1 else 's need'} "
                    "your attention.")
        return "Everything is up to date." if clean else "Still working."

    def work(self):
        self.clean_kept()
        pause, tries = LOOK_EVERY, 0
        while not self.stopping.is_set():
            self.wake.clear()
            try:
                clean = self.round()
                self.on_status(self.status(clean), not clean and not self.asking)
                tries = 0 if clean else tries + 1     # not again and again at once
                pause = LOOK_EVERY if clean else min(2 * 2 ** (tries // 4), 60)
            except Offline as e:
                self.on_status(f"Not connected. {e} Trying again soon.", False)
                pause = min(pause * 2, 120)
            except Refused as e:
                self.on_status(str(e), False)
                if e.code == "sign-in":
                    return
                pause = 60
            except (OSError, sqlite3.Error, names.BadName, KeyError, TypeError) as e:
                self.on_status("Family Sharing could not look at the folder: "
                               f"{e}. Trying again soon.", False)
                pause = 30
            self.wake.wait(pause)

    def listen(self):
        """Waits for the server to say that something changed."""
        mark = ""
        while not self.stopping.is_set():
            try:
                new = self.client.get("/api/wait", timeout=60, mark=mark)["mark"]
                if new != mark:
                    if mark:
                        self.wake.set()
                    mark = new
            except (Offline, Refused, KeyError) as e:
                if getattr(e, "code", "") == "sign-in":
                    return
                self.stopping.wait(20)

    def start(self):
        for job in (self.work, self.listen):
            t = threading.Thread(target=job, daemon=True)
            t.start()
            self.threads.append(t)

    def answer(self, fid, delete):
        """The answer to "you deleted many files": delete them for everybody,
        or bring them back."""
        if delete:
            self.said_yes.add(fid)
        else:
            row = self.q("SELECT * FROM folders WHERE id=?", fid)
            base = self.folder_path(row[0]) if row else ""
            for k in self.q("SELECT path FROM known WHERE folder=?", fid):
                if not os.path.lexists(os.path.join(base, *k["path"].split("/"))):
                    self.forget(fid, k["path"])
            self.run("UPDATE folders SET seq=-1 WHERE id=?", fid)
        self.asking.pop(fid, None)
        self.wake.set()

    def stop(self):
        self.stopping.set()
        self.wake.set()
        if self.threads:
            self.threads[0].join(5)
        if self.lock.acquire(timeout=5):
            self.db.close()
            self.lock.release()
