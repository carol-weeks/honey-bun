"""The Family Sharing window, for Sona and for Windows.

Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3).
License: GNU Affero General Public License, version 3 or later.

Only ordinary system controls are used, and every one has a name, so Linda,
Orca, NVDA, JAWS and Narrator read them.
"""
import hashlib
import os
import shutil
import sys
import tempfile
import threading
from datetime import datetime

import wx

from . import VERSION, api, mail, names, sync, system

ROLES = {"owner": "the owner", "edit": "can look and change",
         "view": "can only look"}
ROLE_CHOICES = ["Look and change: add, change and delete files", "Only look"]


def when(t):
    d = datetime.fromtimestamp(t)
    clock = d.strftime("%I:%M %p").lstrip("0")
    days = (datetime.now().date() - d.date()).days
    if days in (0, 1):
        return f"{'today' if days == 0 else 'yesterday'} at {clock}"
    return f"{d.strftime('%B')} {d.day}, {d.year} at {clock}"


def count(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def and_list(words):
    return words[0] if len(words) == 1 else \
        ", ".join(words[:-1]) + " and " + words[-1]


def name_boxes():
    """On Sona, a label is tied to its box only after the window is there, and
    for a list to the frame around it. Give every box the words of the label
    before it as its name, so a screen reader says it from the start."""
    if system.WINDOWS:
        return
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
    except (ImportError, ValueError):
        return
    label = ""

    def look(w):
        nonlocal label
        if isinstance(w, Gtk.Label):
            label = w.get_text().replace("_", "")
        elif isinstance(w, (Gtk.Entry, Gtk.TreeView, Gtk.TextView)):
            if label:
                w.get_accessible().set_name(label)
            label = ""
        elif isinstance(w, (Gtk.Button, Gtk.MenuBar, Gtk.Scrollbar)):
            label = ""
        elif isinstance(w, Gtk.Container):
            w.forall(look)
    for top in Gtk.Window.list_toplevels():
        label = ""
        look(top)


def alt_keys(dialog, boxes):
    """Alt and the letter of a label go to its box. On Sona, a list's label
    would go to the frame around the list, where the arrow keys do nothing.
    boxes: (label with its letter marked by &, box)."""
    letters = {label[label.index("&") + 1].upper(): box for label, box in boxes
               if "&" in label}

    def on_key(e):
        box = letters.get(chr(e.GetKeyCode()) if 32 < e.GetKeyCode() < 127 else "")
        if box and e.AltDown() and not e.ControlDown():
            box.SetFocus()
        else:
            e.Skip()
    dialog.Bind(wx.EVT_CHAR_HOOK, on_key)


class Form(wx.Dialog):
    """A few boxes to fill in. fields: (key, label, kind, start value), where
    kind is text, password, check, or a list of choices."""

    def __init__(self, parent, title, fields, about="", ok="OK", check=None):
        super().__init__(parent, title=title,
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.boxes, self.check = {}, check
        s = wx.BoxSizer(wx.VERTICAL)
        if about:
            label = wx.StaticText(self, label=about.replace("&", "&&"))
            label.Wrap(560)
            s.Add(label, 0, wx.ALL, 10)
        first = None
        for key, words, kind, start in fields:
            if kind == "check":
                box = wx.CheckBox(self, label=words)
                box.SetValue(bool(start))
            else:
                s.Add(wx.StaticText(self, label=words), 0, wx.LEFT | wx.TOP, 10)
                if isinstance(kind, list):
                    box = wx.ListBox(self, choices=kind, style=wx.LB_SINGLE)
                    if kind:
                        box.SetSelection(start or 0)
                else:
                    box = wx.TextCtrl(self, value=start or "", size=(560, -1),
                                      style=wx.TE_PASSWORD if kind == "password"
                                      else 0)
            s.Add(box, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
            self.boxes[key] = box
            first = first or box
        buttons = wx.StdDialogButtonSizer()
        yes = wx.Button(self, wx.ID_OK, ok)
        yes.SetDefault()
        buttons.AddButton(yes)
        buttons.AddButton(wx.Button(self, wx.ID_CANCEL, "Cancel"))
        buttons.Realize()
        s.Add(buttons, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(s)
        yes.Bind(wx.EVT_BUTTON, self.on_ok)
        alt_keys(self, [(label, self.boxes[key]) for key, label, kind, _ in fields
                        if kind != "check"])
        first.SetFocus()
        name_boxes()

    def values(self):
        return {k: b.GetSelection() if isinstance(b, wx.ListBox) else b.GetValue()
                for k, b in self.boxes.items()}

    def on_ok(self, _):
        wrong = self.check and self.check(self.values())
        if wrong:
            wx.MessageBox(wrong, self.GetTitle(), wx.OK | wx.ICON_WARNING, self)
        else:
            self.EndModal(wx.ID_OK)

    def ask(self):
        """The values, or None after Cancel."""
        with self:
            return self.values() if self.ShowModal() == wx.ID_OK else None


class ListWindow(wx.Dialog):
    """A list with buttons that do something with the chosen line. Each
    button is (label, function of the index)."""

    def __init__(self, parent, title, label, lines, buttons=(), empty="Nothing."):
        super().__init__(parent, title=title,
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.there = bool(lines)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label=label), 0, wx.LEFT | wx.TOP, 10)
        self.list = wx.ListBox(self, choices=lines or [empty], size=(640, 300))
        self.list.SetSelection(0)
        s.Add(self.list, 1, wx.EXPAND | wx.ALL, 10)
        row = wx.BoxSizer(wx.HORIZONTAL)
        for words, fn in buttons:
            b = wx.Button(self, label=words)
            b.Enable(self.there)
            b.Bind(wx.EVT_BUTTON, lambda _e, fn=fn: self.press(fn))
            row.Add(b, 0, wx.RIGHT, 8)
        row.Add(wx.Button(self, wx.ID_CANCEL, "Close"))
        s.Add(row, 0, wx.ALL, 10)
        self.SetSizerAndFit(s)
        self.list.SetFocus()
        alt_keys(self, [(label, self.list)])
        name_boxes()

    def press(self, fn):
        i = self.list.GetSelection()
        if i != wx.NOT_FOUND:
            self.EndModal(wx.ID_CLOSE)
            wx.CallAfter(fn, i)

    def show(self):
        with self:
            self.ShowModal()


class Window(wx.Frame):
    def __init__(self, only_one, background):
        super().__init__(None, title="Family Sharing", size=(900, 640))
        self.only_one = only_one
        self.settings = system.load_settings()
        self.client = self.sync = None
        self.me, self.folders, self.invitations = {}, [], []
        self.files, self.here, self.lines = [], "", []
        self.open_id = None         # the shared folder whose files are listed
        self.busy, self.choose_next = 0, None
        self.asked, self.opened, self.last_problems = set(), [], []
        self.build()
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_key)
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_timer, self.timer)
        self.timer.Start(1000)
        if not (background and self.settings.get("token")):
            self.Show()
        wx.CallLater(200, name_boxes)
        wx.CallAfter(self.begin)

    # ---------- the window ----------
    def build(self):
        panel = wx.Panel(self)
        s = wx.BoxSizer(wx.VERTICAL)

        def part(label, box, grow):
            s.Add(label, 0, wx.LEFT | wx.TOP, 8)
            s.Add(box, grow, wx.EXPAND | wx.ALL, 8)
            return box
        # The label is made before its box: that is how the box gets its name.
        label = wx.StaticText(panel, label="Shared fol&ders")
        self.folder_list = part(label, wx.ListBox(panel), 1)
        self.files_label = wx.StaticText(panel, label="Fi&les")
        self.file_list = part(self.files_label, wx.ListBox(panel), 2)
        label = wx.StaticText(panel, label="Stat&us")
        self.status = part(label, wx.TextCtrl(panel, value="Starting.",
                                              style=wx.TE_READONLY), 0)
        panel.SetSizer(s)
        self.folder_list.Bind(wx.EVT_LISTBOX, lambda _: self.on_folder())
        self.folder_list.Bind(wx.EVT_LISTBOX_DCLICK, lambda _: self.enter())
        self.file_list.Bind(wx.EVT_LISTBOX_DCLICK, lambda _: self.enter())
        self.folder_list.Bind(wx.EVT_CONTEXT_MENU,
                              lambda _: self.popup(self.sharing_items))
        self.file_list.Bind(wx.EVT_CONTEXT_MENU, lambda _: self.popup(self.file_items))

        self.sharing_items = [
            ("&New shared folder\tCtrl+N", self.new_folder),
            ("&Share this folder with somebody\tCtrl+Shift+S", self.share),
            ("&People in this folder\tCtrl+P", self.people_here),
            ("Recent &activity\tCtrl+R", self.activity),
            ("&Deleted files\tCtrl+D", self.deleted), None,
            ("Keep or do not &keep this folder on this computer", self.keep_here),
            ("R&ename this shared folder", self.rename_folder),
            ("&Leave or delete this shared folder", self.leave)]
        self.file_items = [
            ("&Open\tCtrl+O", self.enter_file),
            ("&Add files\tCtrl+Shift+A", self.add_files),
            ("&Make a folder here\tCtrl+Shift+N", self.make_dir),
            ("&Save a copy as\tCtrl+S", self.save_copy),
            ("&Rename\tF2", self.rename_file),
            ("Mo&ve to another place in this shared folder", self.move_file),
            ("&Delete\tDel", self.delete_file),
            ("&Earlier versions\tCtrl+H", self.versions)]
        bar, self.more_items = wx.MenuBar(), []
        for title, items in (
                ("&File", [*self.file_items, None,
                           ("O&pen the Family Sharing folder on this computer\tCtrl+E",
                            self.open_root),
                           ("Open the kept fi&les", self.open_kept), None,
                           ("&Quit, and stop keeping files up to date\tCtrl+Q",
                            self.quit)]),
                ("&Sharing", self.sharing_items),
                ("&Account", [
                    ("&Invite somebody to Family Sharing by email\tCtrl+I", self.invite),
                    ("&People on Family Sharing", self.people_all),
                    ("Email and sign up se&ttings of the server", self.email_settings), None,
                    ("My &email address", self.my_email),
                    ("My &space", self.my_space),
                    ("&Change my password", self.change_password),
                    ("Sign &out", self.sign_out),
                    ("&Delete my account", self.delete_account)]),
                ("&Tools", [
                    ("&Look for changes now\tF5", self.look_now),
                    ("What needs my &attention\tCtrl+T", self.show_problems),
                    ("&Settings", self.change_settings),
                    ("The Family Sharing se&rver on this computer", self.home_server)]),
                ("&Help", [("&Guide\tF1", self.guide),
                           ("&About Family Sharing", self.about)])):
            bar.Append(self.menu(items), title)
            self.more_items.append(items)
        self.SetMenuBar(bar)
        # A list on Sona keeps some keys for itself, such as Control N, before
        # the menu gets them. So the window looks for the menu's keys first.
        self.keys = {(wx.ACCEL_ALT, ord(k)): box.SetFocus for k, box in
                     (("D", self.folder_list), ("L", self.file_list),
                      ("U", self.status))}
        for items in (self.file_items, self.sharing_items, *self.more_items):
            for item in items:
                if item and "\t" in item[0]:
                    entry = wx.AcceleratorEntry()
                    if entry.FromString(item[0]):
                        self.keys[entry.GetFlags(), entry.GetKeyCode()] = item[1]

    def menu(self, items):
        menu = wx.Menu()
        for item in items:
            if item is None:
                menu.AppendSeparator()
            else:
                line = menu.Append(wx.ID_ANY, item[0])
                self.Bind(wx.EVT_MENU, lambda _e, fn=item[1]: fn(), line)
        return menu

    def popup(self, items):
        menu = self.menu(items)
        self.PopupMenu(menu)
        menu.Destroy()

    def on_key(self, e):
        key, plain = e.GetKeyCode(), not e.HasAnyModifiers()
        where = self.FindFocus()
        if plain and key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and where in (
                self.folder_list, self.file_list):
            self.enter()
        elif plain and key == wx.WXK_BACK and where is self.file_list:
            self.up()
        elif key == wx.WXK_DELETE and where is self.status:
            e.Skip()
        else:
            flags = ((wx.ACCEL_CTRL if e.ControlDown() else 0)
                     | (wx.ACCEL_SHIFT if e.ShiftDown() else 0)
                     | (wx.ACCEL_ALT if e.AltDown() else 0))
            fn = self.keys.get((flags, key))
            if fn:
                wx.CallAfter(fn)
            else:
                e.Skip()

    def on_timer(self, _):
        if self.only_one.asked(self.only_one.end):
            return self.finish()
        if self.only_one.asked(self.only_one.ask):
            self.Show()
            self.Iconize(False)
            self.Raise()
            name_boxes()

    def on_close(self, e):
        if not (e.CanVeto() and self.sync):
            self.finish()
            return
        if not self.settings.get("told_closing"):
            self.set(told_closing=True)
            wx.MessageBox("Family Sharing keeps your files up to date while its window is "
                          "closed. Start Family Sharing again to open the window. To stop "
                          "it, choose Quit in the File menu, or press Control Q.",
                          "Family Sharing", wx.OK, self)
        self.Hide()

    def quit(self):
        self.finish()

    def finish(self):
        self.timer.Stop()
        self.Hide()
        if self.sync:
            self.sync.stop()
        for d in self.opened:
            shutil.rmtree(d, ignore_errors=True)
        self.Destroy()

    # ---------- helpers ----------
    def set(self, **changes):
        self.settings.update(changes)
        system.save_settings(self.settings)

    def tell(self, words, sound=""):
        """Shows something in the status, and says it."""
        self.status.SetValue(words)
        if self.settings.get("speak", True):
            system.say(words)
        if sound and self.settings.get("sounds", True):
            system.play(sound)

    def message(self, words, title="Family Sharing", icon=wx.ICON_INFORMATION):
        wx.MessageBox(words, title, wx.OK | icon, self)

    def sure(self, question, yes, no="Cancel"):
        with wx.MessageDialog(self, question, "Family Sharing", wx.YES_NO | wx.NO_DEFAULT
                              | wx.ICON_QUESTION) as d:
            d.SetYesNoLabels("&" + yes, "&" + no)
            return d.ShowModal() == wx.ID_YES

    def do(self, work, then=None, words="", failed=None):
        """Does work beside the window, so that the window goes on answering.
        then gets the result. A problem is told in plain words."""
        self.busy += 1
        if words:
            self.status.SetValue(words)

        def job():
            result = problem = None
            try:
                result = work()
            except (api.Offline, api.Refused, names.BadName, ValueError) as e:
                problem = e
            except api.Changed:
                problem = "The file changed while it was being sent. Please try again."
            except OSError as e:
                problem = f"That did not work. {e.strerror or e}."
            wx.CallAfter(done, result, problem)

        def done(result, problem):
            if not self:                 # the window is gone
                return
            self.busy -= 1
            if problem is None:
                if then:
                    then(result)
            elif getattr(problem, "code", "") == "sign-in" and self.sync:
                self.signed_out()
            else:
                self.status.SetValue(str(problem))
                self.message(str(problem), icon=wx.ICON_WARNING)
                if failed:
                    failed()
        threading.Thread(target=job, daemon=True).start()

    def change(self, work, words, sound="done"):
        """Something that changes a folder; then show and say it."""
        def then(_):
            self.tell(words, sound)
            self.look_now(quiet=True)
        self.do(work, then)

    # ---------- signing in ----------
    def begin(self):
        s = self.settings
        if not s.get("token"):
            return self.welcome()

        def work():
            if s.get("home_server"):
                system.start_server(s["home_server"] == "everywhere")
        self.do(work, lambda _: self.signed_in(), "Connecting.")

    def welcome(self):
        v = Form(self, "Welcome to Family Sharing", [("choice", "&What would you like to do", [
            "Sign in", "Sign up: ask for an account",
            "Join with an invitation from an email",
            "Set up Family Sharing on this computer, to keep the files here"], 0)]).ask()
        if not v:
            self.status.SetValue("You are not signed in. To sign in, press F5.")
            return
        (self.ask_sign_in, self.ask_sign_up, self.ask_join,
         self.ask_setup)[v["choice"]]()

    def ask_sign_in(self, start=None):
        start = start or {}
        v = Form(self, "Sign in to Family Sharing", [
            ("address", "Address of the &server", "text",
             start.get("address", self.settings.get("address", ""))),
            ("username", "&User name", "text",
             start.get("username", self.settings.get("username", ""))),
            ("password", "&Password", "password", "")], ok="Sign in").ask()
        if not v:
            return self.welcome()

        def work():
            c = api.Client(v["address"])
            c.hello()
            c.token = c.post("/api/sign-in", username=v["username"],
                             password=v["password"])["token"]
            return c
        self.do(work, self.new_client, "Signing in.", lambda: self.ask_sign_in(v))

    @staticmethod
    def check_account(v):
        if v["password"] != v["again"]:
            return "The two passwords are not the same."
        if len(v["password"]) < 10:
            return ("Please use a password of at least 10 letters. Three or four words "
                    "together work well.")
        return None

    def account_fields(self, v):
        return [("name", "Your &name, as others see it", "text", v.get("name", "")),
                ("username", "A &user name, with no spaces", "text",
                 v.get("username", "")),
                ("password", "A &password of at least 10 letters", "password", ""),
                ("again", "The password a&gain", "password", "")]

    def ask_sign_up(self, start=None):
        start = start or {}

        def check(v):
            try:
                mail.tidy(v["email"])
            except ValueError as e:
                return str(e)
            return self.check_account(v)
        v = Form(self, "Sign up for Family Sharing", [
            ("address", "Address of the &server", "text",
             start.get("address", self.settings.get("address", ""))),
            ("email", "Your &email address", "text", start.get("email", "")),
            *self.account_fields(start)],
            "The person who runs Family Sharing is asked to let you in. After that you "
            "can sign in.", "Sign up", check).ask()
        if not v:
            return self.welcome()

        def work():
            c = api.Client(v["address"])
            c.hello()
            c.post("/api/sign-up", name=v["name"], username=v["username"],
                   email=v["email"], password=v["password"])
            return c.address

        def then(address):
            self.set(address=address, username=v["username"].strip().lower())
            self.tell("You signed up.", "done")
            self.message("You signed up. The person who runs Family Sharing is asked to "
                         "let you in. After that, start Family Sharing and choose Sign "
                         "in.")
            self.welcome()
        self.do(work, then, "Signing up.", lambda: self.ask_sign_up(v))

    def answer_sign_up(self, i):
        client = self.client
        with wx.MessageDialog(
                self, f"{i['name']} wants an account. User name {i['username']}, email "
                f"address {i['email']}. The email address was not checked. Only say yes "
                "if you know this person.", "Sign up",
                wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION) as d:
            d.SetYesNoCancelLabels("&Yes, let them in", "&No", "&Decide later")
            result = d.ShowModal()
        if result not in (wx.ID_YES, wx.ID_NO):
            return
        yes = result == wx.ID_YES

        def then(data):
            self.tell(f"{i['name']} has an account now." + (
                " They got an email about it." if data["sent"] else
                " Please tell them that they can sign in.") if yes else
                f"You said no to {i['name']}.", "done")
            self.look_now(quiet=True)
        self.do(lambda: client.post("/api/admin/sign-up", id=i["id"], yes=yes), then)

    def ask_join(self, start=None):
        start = start or {}
        v = Form(self, "Join Family Sharing", [
            ("link", "The &link from the email", "text", start.get("link", "")),
            *self.account_fields(start)],
            "Family Sharing is only for people with an invitation. Copy the link from the "
            "email into the first box. If you already accepted on the web page, choose "
            "Cancel, and then Sign in.", "Join", self.check_account).ask()
        if not v:
            return self.welcome()

        def work():
            address, slash, code = v["link"].strip().rpartition("/i/")
            if not slash:
                raise ValueError("That is not the link of an invitation. It has a slash, "
                                 "an i and a slash before the code.")
            return self.join(address, code, v)
        self.do(work, self.new_client,
                "Joining.", lambda: self.ask_join(v))

    @staticmethod
    def join(address, code, v):
        c = api.Client(address)
        c.hello()
        c.token = c.post("/api/join", code=code, name=v["name"],
                         username=v["username"], password=v["password"])["token"]
        return c

    def ask_setup(self, start=None):
        start = start or {}
        v = Form(self, "Set up Family Sharing on this computer", [
            *self.account_fields(start),
            ("reach", "&Who can connect", ["Only this computer",
                                           "Other computers in my home network too"],
             start.get("reach", 0))],
            "This computer will keep the files, and has to be on when others want them. "
            "You will be the administrator, who invites other people.", "Set up",
            self.check_account).ask()
        if not v:
            return self.welcome()

        def work():
            if not system.start_server(bool(v["reach"])):
                raise OSError(0, "The server did not start")
            code = system.setup_code()
            if not code:
                raise ValueError("Family Sharing is set up on this computer already. "
                                 "Please choose Sign in, with the address "
                                 f"localhost:{system.SERVER_PORT}.")
            c = self.join(f"localhost:{system.SERVER_PORT}", code, v)
            self.settings["home_server"] = "everywhere" if v["reach"] else "here"
            return c
        self.do(work, self.new_client, "Setting up.", lambda: self.ask_setup(v))

    def new_client(self, client):
        self.settings.update(address=client.address, token=client.token)
        if "start_with_computer" not in self.settings:
            self.settings["start_with_computer"] = self.sure(
                "Should Family Sharing start by itself when you turn on the computer, so "
                "that your files are always up to date?", "Yes, start by itself", "No")
            system.start_with_computer(self.settings["start_with_computer"])
        system.save_settings(self.settings)
        self.signed_in(new=True)

    def signed_in(self, new=False):
        s = self.settings
        try:
            self.client = api.Client(s["address"], s["token"])
        except ValueError as e:
            self.message(str(e))
            return self.welcome()

        def then(me):
            self.me = me
            self.set(username=me["username"], name=me["name"])
            self.start_sync()
            if new:
                self.message(f"Welcome, {me['name']}. Your folder is called Family Sharing, "
                             "and it is in your home folder. What you put in the "
                             "folders inside it is kept up to date by itself. Nobody "
                             "else can see a folder until you share it. For help, "
                             "press F1.")
                self.folder_list.SetFocus()

        def offline():
            self.start_sync()        # it goes on trying by itself
        self.do(lambda: self.client.get("/api/me"), then, "Connecting.", offline)

    def start_sync(self):
        s = self.settings
        account = hashlib.sha256(
            f"{s['address']} {s.get('username', '')}".encode()).hexdigest()[:16]
        data = os.path.join(system.folder("data"), "accounts", account)
        os.makedirs(data, mode=0o700, exist_ok=True)
        self.sync = sync.Sync(
            self.client, s.get("root") or os.path.expanduser(
                os.path.join("~", "Family Sharing")),
            data, s.get("name", "me"),
            lambda words, busy: wx.CallAfter(self.on_status, words, busy),
            lambda items: wx.CallAfter(self.on_news, items))
        self.sync.start()

    def stop_sync(self):
        if self.sync:
            self.sync.stop()
            self.sync = None
        self.client, self.folders, self.invitations, self.files = None, [], [], []
        self.open_id = None
        self.folder_list.Clear()
        self.file_list.Clear()

    def signed_out(self):
        self.stop_sync()
        self.settings.pop("token", None)
        system.save_settings(self.settings)
        self.Show()
        self.message("You are signed out. Please sign in again. The files in your Sona "
                     "Share folder are still there.")
        self.welcome()

    def sign_out(self):
        if not self.client or not self.sure(
                "Sign out? The files in your Family Sharing folder stay on this computer, "
                "but are not kept up to date.", "Sign out"):
            return
        client = self.client

        def then(_):
            self.stop_sync()
            self.settings.pop("token", None)
            system.save_settings(self.settings)
            self.welcome()
        self.do(lambda: client.post("/api/sign-out"), then)

    # ---------- news from the syncing ----------
    def on_status(self, words, busy):
        if not self or not self.sync:
            return
        if not self.busy and self.status.GetValue() != words:
            self.status.SetValue(words)
        if busy:
            return
        if words == "Please sign in.":
            return self.signed_out()
        if self.sync.overview:
            self.show_folders(self.sync.overview)
            if not self.me:              # it started without a connection
                client = self.client
                self.me = {"name": ""}
                self.do(lambda: client.get("/api/me"),
                        lambda me: setattr(self, "me", me))
        fresh = [p for p in self.sync.problems if p not in self.last_problems]
        self.last_problems = list(self.sync.problems)
        if fresh:
            self.tell(fresh[0] if len(fresh) == 1 else
                      f"{len(fresh)} things need your attention. Press Control T.",
                      "attention")
        for fid, (title, n) in list(self.sync.asking.items()):
            if fid not in self.asked:
                self.asked.add(fid)
                self.ask_many(fid, title, n)

    def ask_many(self, fid, title, n):
        self.Show()
        self.Raise()
        yes = self.sure(f"{n} files are gone from the folder {title} on this computer. "
                        "Do you want to delete them for everybody in the folder?",
                        "Delete them for everybody", "Bring them back")
        self.asked.discard(fid)
        if self.sync:
            self.sync.answer(fid, yes)

    def on_news(self, items):
        if self and self.sync:
            self.tell(" ".join(items[:3]) + (f" And {len(items) - 3} more."
                                             if len(items) > 3 else ""), "news")

    def show_folders(self, overview):
        # Sign ups, for administrators, are at the top with the invitations.
        before = {("s" if "username" in i else "i", i["id"]) for i in self.invitations}
        signups = overview.get("signups", [])
        self.invitations = signups + overview["invitations"]
        self.folders = overview["folders"]
        lines = [f"Sign up: {i['name']} wants an account. Press Enter to answer."
                 for i in signups]
        lines += [f"Invitation: {i['from']['name']} wants to share {i['name']} with you. "
                  "Press Enter to answer." for i in overview["invitations"]]
        for f in self.folders:
            others = [p["name"] + ("" if p["joined"] else ", who has not answered yet")
                      for p in f["people"] if p["username"] != self.settings.get(
                          "username")]
            others += [f"{e['email']}, who has not answered yet"
                       for e in f.get("emails", []) if e["email"] and not any(
                           not p["joined"] for p in f["people"])]
            if f["yours"]:
                who = "shared with " + and_list(others) if others else \
                    "only you can see it"
            else:
                who = f"from {f['owner']['name']}, you {ROLES[f['role']]}"
            lines.append(f"{f['name']}, {who}, {count(f['files'], 'file')}, "
                         f"{names.size_words(f['size'])}"
                         + ("" if self.sync.is_wanted(f["id"]) else
                            ", not kept on this computer"))
        ids = [("s", i["id"]) for i in signups] + [
            ("i", i["id"]) for i in overview["invitations"]] + [
            ("f", f["id"]) for f in self.folders]
        self.fill(self.folder_list, lines or ["No folders yet. Press Control N to "
                                              "make one."], ids, "folder_ids")
        asking = [i for i in signups if ("s", i["id"]) not in before]
        if asking:
            self.tell(f"{asking[0]['name']} wants an account" + (
                f", and {len(asking) - 1} more" if len(asking) > 1 else "")
                + ". It is at the top of the list of shared folders.", "invitation")
        new = [i for i in overview["invitations"] if ("i", i["id"]) not in before]
        if new:
            self.tell(f"{new[0]['from']['name']} wants to share {new[0]['name']} with "
                      "you. The invitation is in the list of shared folders.",
                      "invitation")
        self.on_folder()

    def fill(self, box, lines, ids, attr):
        """New lines, with the same thing chosen as before, and nothing touched
        when nothing changed, so a screen reader is not disturbed."""
        i = box.GetSelection()
        old = getattr(self, attr, [])
        chosen = old[i] if 0 <= i < len(old) else None
        if self.choose_next in ids:             # it was made a moment ago
            chosen, self.choose_next = self.choose_next, None
        setattr(self, attr, ids)
        want = ids.index(chosen) if chosen in ids else max(0, min(i, len(lines) - 1))
        if box.GetStrings() != lines:
            if box.GetCount() == len(lines):
                for n, line in enumerate(lines):
                    if box.GetString(n) != line:
                        box.SetString(n, line)
            else:
                box.Set(lines)
        if box.GetSelection() != want:
            box.SetSelection(want)

    # ---------- moving around ----------
    def chosen_folder(self, tell=True):
        i = self.folder_list.GetSelection() - len(self.invitations)
        if 0 <= i < len(self.folders):
            return self.folders[i]
        if tell:
            self.message("Please choose a folder in the list of shared folders first.")
        return None

    def on_folder(self):
        f = self.chosen_folder(tell=False)
        if not f:
            self.open_id, self.files, self.here = None, [], ""
            return self.show_files()
        if f["id"] != self.open_id:
            self.open_id, self.here, self.files = f["id"], "", None
            self.file_seq = -1
            self.show_files()
        if self.file_seq == f["seq"]:
            return
        fid, client = f["id"], self.client

        def work():
            try:
                return client.get(f"/api/folders/{fid}/files")
            except (api.Offline, api.Refused):
                return None            # the status says so already

        def then(data):
            if data and self.open_id == fid:
                self.files, self.file_seq = data["files"], data["seq"]
                dirs = {r["path"] for r in self.files if r["kind"] == "dir"}
                while self.here and self.here not in dirs:
                    self.here = self.here.rpartition("/")[0]
                self.show_files()
        self.do(work, then)

    def show_files(self):
        start = self.here + "/" if self.here else ""
        rows = [r for r in self.files or [] if r["path"].startswith(start)
                and "/" not in r["path"][len(start):]]
        rows.sort(key=lambda r: (r["kind"] != "dir", names.key(r["path"])))
        self.rows, lines = rows, []
        for r in rows:
            name = r["path"][len(start):]
            if r["kind"] == "dir":
                inside = sum(1 for x in self.files if x["kind"] == "file"
                             and x["path"].startswith(r["path"] + "/"))
                lines.append(f"{name}, folder, {count(inside, 'file')}")
            else:
                lines.append(f"{name}, {names.size_words(r['size'])}, from {r['by']}, "
                             f"{when(r['at'])}")
        empty = "Loading." if self.files is None else "This folder is empty."
        if self.open_id is None:
            empty = "No folder is chosen."
        self.fill(self.file_list, lines or [empty], [r["path"] for r in rows],
                  "file_ids")

    def enter(self):
        if self.FindFocus() is self.file_list:
            return self.enter_file()
        i = self.folder_list.GetSelection()
        if 0 <= i < len(self.invitations):
            i = self.invitations[i]
            return self.answer_sign_up(i) if "username" in i else self.answer(i)
        if self.chosen_folder(tell=False):
            self.file_list.SetFocus()
        elif self.client:
            self.new_folder()

    def up(self):
        if not self.here:
            return self.folder_list.SetFocus()
        old, self.here = self.here, self.here.rpartition("/")[0]
        self.show_files()
        if old in self.file_ids:
            self.file_list.SetSelection(self.file_ids.index(old))
        self.say_place()

    def say_place(self):
        f = self.chosen_folder(tell=False)
        if f:
            self.tell(self.here.split("/")[-1] if self.here else f["name"])

    def chosen_file(self, tell=True):
        i = self.file_list.GetSelection()
        if self.open_id is not None and 0 <= i < len(self.rows):
            return self.rows[i]
        if tell:
            self.message("Please choose a file in the list of files first.")
        return None

    def local(self, r):
        """The copy of a file on this computer, if it is there."""
        base = self.sync and self.sync.local_folder(self.open_id)
        path = base and os.path.join(base, *names.check_path(r["path"]).split("/"))
        return path if path and os.path.exists(path) else None

    def enter_file(self):
        r = self.chosen_file()
        if not r:
            return
        if r["kind"] == "dir":
            self.here = r["path"]
            self.show_files()
            self.file_list.SetSelection(0)
            return self.say_place()
        name = r["path"].split("/")[-1]
        if system.is_program(name) and not self.sure(
                f"{name} is a kind of file that can run on this computer and change it. "
                f"It comes from {r['by']}. Only open it if you expected it.",
                "Open it"):
            return
        path = self.local(r)
        if path:
            return self.do(lambda: system.open_path(path), None, f"Opening {name}.")
        fid, client = self.open_id, self.client
        folder = tempfile.mkdtemp(prefix="family-sharing-")
        self.opened.append(folder)

        def work():
            target = os.path.join(folder, names.check_name(name))
            with open(target, "wb") as f:
                client.download(fid, r["path"], f)
            os.chmod(target, 0o400)
            system.open_path(target)
        self.do(work, lambda _: self.status.SetValue(
            f"Opened a copy of {name} that you can only read."), f"Getting {name}.")

    # ---------- files ----------
    def may_change(self):
        f = self.chosen_folder()
        if f and f["role"] == "view":
            self.message(f"You can only look at {f['name']}. {f['owner']['name']} can "
                         "let you change it.")
            return None
        return f

    def add_files(self):
        f = self.may_change()
        if not f:
            return
        with wx.FileDialog(self, "Add files to " + f["name"],
                           style=wx.FD_OPEN | wx.FD_MULTIPLE
                           | wx.FD_FILE_MUST_EXIST) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            paths = d.GetPaths()
        self.send_files(f, paths)

    def send_files(self, f, paths):
        client, start = self.client, self.here + "/" if self.here else ""
        there = {names.key(r["path"]): r for r in self.files or []}
        taken = [p for p in paths if names.key(start + os.path.basename(p)) in there]
        if taken and not self.sure(
                f"{and_list([os.path.basename(p) for p in taken[:5]])}: there "
                f"{'is a file' if len(taken) == 1 else 'are files'} with that name "
                "already. Replace? The earlier version is kept for 30 days.", "Replace"):
            return

        def work():
            for n, p in enumerate(paths, 1):
                name = names.check_name(os.path.basename(p))
                wx.CallAfter(self.status.SetValue,
                             f"Sending {name}, {n} of {len(paths)}.")
                old = there.get(names.key(start + name))
                client.upload(f["id"], start + name, p, old["rev"] if old else 0)
        self.change(work, f"Added {count(len(paths), 'file')} to {f['name']}.")

    def make_dir(self):
        f = self.may_change()
        v = f and Form(self, "Make a folder", [("name", "&Name", "text", "")]).ask()
        if v:
            client = self.client
            path = (self.here + "/" if self.here else "") + v["name"].strip()
            self.change(lambda: client.post(f"/api/folders/{f['id']}/make-dir",
                                            path=names.check_path(path)),
                        f"Made the folder {v['name'].strip()}.")

    def save_copy(self):
        r = self.chosen_file()
        if not r or r["kind"] == "dir":
            return r and self.message("Please choose one file. Whole folders are in the "
                                      "Family Sharing folder on this computer.")
        name = r["path"].split("/")[-1]
        with wx.FileDialog(self, "Save a copy", defaultFile=name,
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            target = d.GetPath()

        client, fid = self.client, self.open_id

        def work():
            part = target + names.PART
            try:
                with open(part, "wb") as f:
                    if client.download(fid, r["path"], f) != r["sha256"]:
                        raise api.Changed
                os.replace(part, target)
            finally:
                if os.path.exists(part):
                    os.unlink(part)
        self.do(work, lambda _: self.tell("Saved " + os.path.basename(target) + ".",
                                          "done"),
                "Getting " + r["path"].split("/")[-1] + ".")

    def rename_file(self):
        f = self.may_change()
        r = f and self.chosen_file()
        if not r:
            return
        folder, _, name = r["path"].rpartition("/")
        v = Form(self, "Rename", [("name", "New &name", "text", name)]).ask()
        if v and v["name"].strip() != name:
            self.move(f, r, (folder + "/" if folder else "") + v["name"].strip(),
                      f"Renamed to {v['name'].strip()}.")

    def move(self, f, r, to, words):
        client = self.client
        self.change(lambda: client.post(f"/api/folders/{f['id']}/move", path=r["path"],
                                        to=names.check_path(to)), words)

    def move_file(self):
        f = self.may_change()
        r = f and self.chosen_file()
        if not r:
            return
        places = [""] + sorted(x["path"] for x in self.files if x["kind"] == "dir"
                               and x["path"] != r["path"]
                               and not x["path"].startswith(r["path"] + "/"))
        folder, _, name = r["path"].rpartition("/")
        places = [p for p in places if p != folder]
        if not places:
            return self.message("There is no other folder in this shared folder. You "
                                "can make one with Control Shift N.")
        v = Form(self, "Move " + name, [("place", "Move it &to", [
            p.replace("/", ", then ") if p else f"The top of {f['name']}"
            for p in places], 0)], ok="Move").ask()
        if v:
            to = places[v["place"]]
            self.move(f, r, (to + "/" if to else "") + name, f"Moved {name}.")

    def delete_file(self):
        if self.FindFocus() is self.folder_list:
            return self.leave()
        f = self.may_change()
        r = f and self.chosen_file()
        if not r:
            return
        name, client = r["path"].split("/")[-1], self.client
        inside = " and everything in it" if r["kind"] == "dir" else ""
        everybody = " for everybody in the folder" if len(f["people"]) > 1 else ""
        if self.sure(f"Delete {name}{inside}{everybody}? You can bring it back for "
                     f"{self.me.get('keep_days', 30)} days, with Deleted files in the "
                     "Sharing menu.", "Delete"):
            self.change(lambda: client.post(f"/api/folders/{f['id']}/delete",
                                            path=r["path"], base=r["rev"]),
                        f"Deleted {name}.")

    def restore(self, f, v, words):
        client = self.client
        self.change(lambda: client.post(f"/api/folders/{f['id']}/restore", id=v["id"]),
                    words)

    def versions(self):
        f = self.chosen_folder()
        r = f and self.chosen_file()
        if not r or r["kind"] == "dir":
            return
        client = self.client

        def then(data):
            rows = data["files"]
            ListWindow(self, "Earlier versions of " + r["path"].split("/")[-1],
                       "&Versions", [f"From {v['by']}, {when(v['at'])}, "
                                     f"{names.size_words(v['size'])}" for v in rows],
                       [("&Bring this version back", lambda i: self.restore(
                           f, rows[i], "The earlier version is back. The newer one is "
                           "kept too."))],
                       "There are no earlier versions.").show()
        self.do(lambda: client.get(f"/api/folders/{f['id']}/versions",
                                   path=r["path"]), then)

    def deleted(self):
        f, client = self.chosen_folder(), self.client
        if not f:
            return

        def then(data):
            rows = data["files"]
            ListWindow(self, "Deleted files in " + f["name"], "&Deleted files",
                       [f"{v['path']}, deleted by {v['gone_by']}, {when(v['gone_at'])}"
                        for v in rows],
                       [("&Bring it back", lambda i: self.restore(
                           f, rows[i], f"{rows[i]['path']} is back."))],
                       "No files were deleted in the last 30 days.").show()
        self.do(lambda: client.get(f"/api/folders/{f['id']}/deleted"), then)

    # ---------- sharing ----------
    def new_folder(self):
        client = self.client
        v = client and Form(self, "New shared folder", [
            ("name", "&Name", "text", "")],
            "Only you can see the folder until you share it with somebody.",
            "Make it").ask()
        if v:
            def work():
                made = client.post("/api/folders", name=v["name"])["id"]
                self.choose_next = ("f", made)
            self.change(work,
                        f"Made the folder {v['name'].strip()}. To share it, choose it "
                        "and press Control Shift S.")

    def owner_only(self, f):
        if f and f["role"] != "owner":
            self.message(f"This folder belongs to {f['owner']['name']}, who decides who "
                         "is in it.")
            return None
        return f

    def share(self):
        f = self.owner_only(self.chosen_folder())
        if not f:
            return
        client, inside = self.client, {p["username"] for p in f["people"]}

        def check(v):
            if v["who"]:
                return None
            try:
                mail.tidy(v["email"])
            except ValueError:
                return "Please type the person's email address, or choose somebody."
            return None

        def then(data):
            others = [p for p in data["people"] if p["username"] not in inside]
            v = Form(self, "Share " + f["name"], [
                ("who", "Share &with", ["Somebody by email"] + [
                    f"{p['name']}, user name {p['username']}" for p in others], 0),
                ("email", "&Email address, when you share by email", "text", ""),
                ("role", "What they &may do", ROLE_CHOICES, 0)], ok="Share",
                check=check).ask()
            if not v:
                return
            role = ("edit", "view")[v["role"]]
            if not v["who"]:
                return self.invite_by_email(v["email"], f, role)
            p = others[v["who"] - 1]
            self.change(lambda: client.post(
                f"/api/folders/{f['id']}/share", username=p["username"], role=role),
                f"{p['name']} is invited to {f['name']}.")
        self.do(lambda: client.get("/api/people"), then)

    def reachable(self):
        """The server's address for other people, and a warning if it is only
        good at home."""
        address = self.settings["address"]
        if "localhost" not in address and "127.0.0.1" not in address:
            home = address.startswith("http:")
            return address, ("The link works only inside your home network, because the "
                             "server is not on the internet." if home else "")
        address = f"http://{system.home_address()}:{system.SERVER_PORT}"
        if self.settings.get("home_server") == "everywhere":
            return address, ("The link works only inside your home network, because the "
                             "server is not on the internet.")
        return address, ("The link does not work on other computers yet, because the "
                         "server lets in only this computer. You can change that in the "
                         "Tools menu, The Family Sharing server on this computer.")

    def invite_by_email(self, to, f=None, role=None):
        client, more = self.client, {}
        to = mail.tidy(to)
        if f:
            more = {"folder": f["id"], "role": role}

        def then(data):
            self.look_now(quiet=True)
            if data["sent"]:
                return self.tell(f"The invitation is sent to {to}.", "done")
            address, warning = self.reachable()
            subject, words, _ = mail.invitation(
                self.settings.get("name", "Somebody"), f and f["name"], role, address,
                data["code"], data["days"])
            opened = system.write_email(to, subject, words)
            self.message((f"The invitation to {to} is ready in your mail program. Press "
                          "Send there." if opened else "No mail program could be opened. "
                          f"Please send this to {to} yourself:\n\n{words}")
                         + ("\n\n" + warning if warning else ""), "Invitation")
        self.do(lambda: client.post("/api/email-invites", email=to, **more), then,
                f"Inviting {to}.")

    def people_here(self):
        f, client = self.chosen_folder(), self.client
        if not f:
            return
        waiting = [dict(e, name=e["email"], joined=False)
                   for e in f.get("emails", []) if e["email"]]
        people = f["people"] + waiting

        def other(i):
            if people[i]["role"] == "owner":
                self.message("That is the owner of the folder.")
                return None
            return people[i]

        def role(i):
            p = other(i)
            if p and "email" in p:
                return self.message("This person has not answered the email yet. To "
                                    "change what they may do, invite them again.")
            v = p and Form(self, p["name"], [("role", "What they &may do", ROLE_CHOICES,
                                              int(p["role"] == "view"))]).ask()
            if v:
                self.change(lambda: client.post(
                    f"/api/folders/{f['id']}/share", username=p["username"],
                    role=("edit", "view")[v["role"]]),
                    f"{p['name']} {('can look and change', 'can only look')[v['role']]}.")

        def out(i):
            p = other(i)
            if p and "email" in p:
                if self.sure(f"Take back the invitation to {p['email']}?",
                             "Take it back"):
                    self.change(lambda: client.post(
                        f"/api/folders/{f['id']}/cancel-email", email=p["email"]),
                        "The invitation is taken back.")
                return
            if p and self.sure(f"Take {p['name']} out of {f['name']}? They keep the "
                               "files that are on their computer already.", "Take out"):
                self.change(lambda: client.post(
                    f"/api/folders/{f['id']}/remove-person", username=p["username"]),
                    f"{p['name']} is not in {f['name']} any more.")
        ListWindow(self, "People in " + f["name"], "&People", [
            f"{p['name']}, {ROLES[p['role']]}"
            + ("" if p["joined"] else ", invited by email, has not answered yet"
               if "email" in p else ", has not answered yet") for p in people],
            [("&Change what they may do", role), ("&Take out", out)]
            if f["role"] == "owner" else []).show()

    def answer(self, i):
        client = self.client
        with wx.MessageDialog(
                self, f"{i['from']['name']} wants to share the folder {i['name']} with "
                f"you. You {ROLES[i['role']]}. If you say yes, its files are kept on "
                "this computer too.", "Invitation",
                wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION) as d:
            d.SetYesNoCancelLabels("&Yes, join", "&No, thanks", "&Decide later")
            result = d.ShowModal()
        if result in (wx.ID_YES, wx.ID_NO):
            yes = result == wx.ID_YES
            self.change(lambda: client.post(f"/api/folders/{i['id']}/answer", yes=yes),
                        f"You joined {i['name']}." if yes else
                        "You said no to the invitation.")

    def rename_folder(self):
        f, client = self.owner_only(self.chosen_folder()), self.client
        v = f and Form(self, "Rename " + f["name"], [
            ("name", "New &name", "text", f["name"])]).ask()
        if v and v["name"].strip() != f["name"]:
            self.change(lambda: client.post(f"/api/folders/{f['id']}/rename",
                                            name=v["name"]),
                        f"The folder is now called {v['name'].strip()}.")

    def leave(self):
        f, client = self.chosen_folder(), self.client
        if not f:
            return
        if f["role"] == "owner":
            if self.sure(f"Delete the shared folder {f['name']} with its "
                         f"{count(f['files'], 'file')}, for everybody? The server does "
                         "not keep a copy. The copies on people's computers are moved "
                         "to their kept files for 30 days.", "Delete for everybody"):
                self.change(lambda: client.delete(f"/api/folders/{f['id']}"),
                            f"Deleted the shared folder {f['name']}.")
        elif self.sure(f"Leave {f['name']}? Your copy of it is moved to your kept files. "
                       f"To come back, {f['owner']['name']} has to invite you again.",
                       "Leave"):
            me = self.settings["username"]
            self.change(lambda: client.post(f"/api/folders/{f['id']}/remove-person",
                                            username=me), f"You left {f['name']}.")

    def keep_here(self):
        f = self.chosen_folder()
        if not f or not self.sync:
            return
        if self.sync.is_wanted(f["id"]):
            if self.sure(f"{f['name']} is kept on this computer. Stop keeping it up to "
                         "date here? You can still use it in this window. The files "
                         "that are on this computer now stay where they are.",
                         "Stop keeping it here"):
                self.sync.set_wanted(f["id"], False)
                self.tell(f"{f['name']} is not kept up to date on this computer.")
        else:
            self.sync.set_wanted(f["id"], True)
            self.tell(f"{f['name']} is kept on this computer again.")

    def activity(self):
        f, client = self.chosen_folder(), self.client
        if f:
            self.do(lambda: client.get(f"/api/folders/{f['id']}/activity"),
                    lambda data: ListWindow(
                        self, "Recent activity in " + f["name"], "&Activity",
                        [f"{a['who']} {a['action']} {a['item']}, {when(a['at'])}"
                         for a in data["activity"]], (), "Nothing yet.").show())

    # ---------- account ----------
    def invite(self):
        if not self.client:
            return
        if not self.me.get("admin"):
            return self.message("Only an administrator can invite somebody without a "
                                "folder. You can share one of your folders by email with "
                                "Control Shift S.")

        def check(v):
            try:
                mail.tidy(v["email"])
            except ValueError as e:
                return str(e)
            return None
        v = Form(self, "Invite somebody to Family Sharing", [
            ("email", "&Email address", "text", "")],
            "They get an email with a link to accept.", "Invite", check).ask()
        if v:
            self.invite_by_email(v["email"])

    def my_email(self):
        client = self.client
        v = client and Form(self, "My email address", [
            ("email", "&Email address", "text", self.me.get("email", ""))],
            "Invitations to this address go to your account, and you can accept them from "
            "the email with one press. You get an email first, to check the address.",
            ).ask()
        if v:
            self.do(lambda: client.post("/api/me/email", email=v["email"]),
                    lambda _: self.tell("Please open the link in the email that was sent "
                                        "to you.", "done"))

    def email_settings(self):
        client = self.client
        if not client:
            return

        def then(s):
            v = Form(self, "Email and sign up settings of the server", [
                ("host", "&Mail server, such as smtp.gmail.com", "text",
                 s.get("host", "")),
                ("port", "P&ort", "text", str(s.get("port", 587))),
                ("user", "&User name of the email account", "text", s.get("user", "")),
                ("password", "&Password of the email account", "password", ""),
                ("sender", "&Email address the invitations come from", "text",
                 s.get("sender", "")),
                ("public", "&Address of Family Sharing, for the links", "text",
                 s.get("public") or self.reachable()[0]),
                ("members_invite", "Everybody may &bring in new people by sharing a "
                 "folder", "check", s.get("members_invite", True)),
                ("sign_up", "People may ask for an account with &Sign up", "check",
                 s.get("sign_up", True))],
                "With these, the server sends invitations by itself. Gmail needs an app "
                "password, not your usual one. Leave the mail server empty to send "
                "invitations from your own mail program. Leave the password empty to keep "
                "the one from before. A test email is sent first.", "Save").ask()
            if v:
                self.do(lambda: client.post("/api/admin/settings", **v),
                        lambda _: self.tell(
                            "Saved. The test email was sent." if v["host"] else "Saved. "
                            "Invitations open in your own mail program.", "done"),
                        "Testing the email settings.")
        self.do(lambda: client.get("/api/admin/settings"), then)

    def people_all(self):
        client = self.client
        if not client:
            return

        def then(data):
            people = data["people"]

            def act(action, done, question=None, **more):
                def press(i):
                    p = people[i]
                    if question and not self.sure(question.format(**p), "Yes"):
                        return

                    def told(answer):
                        self.tell(done.format(**p), "done")
                        if answer.get("password"):
                            self.message(f"The new password of {p['name']} is "
                                         f"{answer['password']}. Tell them to change it.")
                    self.do(lambda: client.post("/api/admin/person", action=action,
                                                username=p["username"], **more), told)
                return press

            def space(i):
                v = Form(self, "Space for " + people[i]["name"],
                         [("gb", "&Space in GB", "text", "10")]).ask()
                if v:
                    try:
                        gb = float(v["gb"])
                    except ValueError:
                        return self.message("Please type a number.")
                    act("space", "{name} has " + v["gb"] + " GB of space.", gb=gb)(i)

            def admin(i):
                if people[i]["admin"]:
                    act("not-admin", "{name} is not an administrator any more.")(i)
                else:
                    act("admin", "{name} is an administrator now.",
                        "Make {name} an administrator, who can invite and remove "
                        "people?")(i)
            ListWindow(self, "People on Family Sharing", "&People", [
                f"{p['name']}, user name {p['username']}"
                + (", you" if p["you"] else "")
                + (", administrator" if p["admin"] else "") for p in people],
                [("New pass&word", act(
                    "new-password", "{name} has a new password.",
                    "Give {name} a new password? They are signed out everywhere.")),
                 ("Change the &space", space),
                 ("&Administrator, yes or no", admin),
                 ("&Remove", act(
                     "remove", "{name} is removed.", "Remove {name} from Family Sharing? "
                     "The folders they own are deleted for everybody."))]
                if self.me.get("admin") else []).show()
        self.do(lambda: client.get("/api/people"), then)

    def my_space(self):
        client = self.client
        if client:
            self.do(lambda: client.get("/api/me"), lambda me: self.message(
                f"You use {names.size_words(me['used'])} of your "
                f"{names.size_words(me['space'])}. Only the folders you own count.",
                "My space"))

    def change_password(self):
        client = self.client
        v = client and Form(self, "Change my password", [
            ("old", "Your password &now", "password", ""),
            ("password", "A new &password of at least 10 letters", "password", ""),
            ("again", "The new password a&gain", "password", "")],
            "Your other computers are signed out.", check=self.check_account).ask()
        if v:
            def then(data):
                client.token = data["token"]
                self.set(token=data["token"])
                self.tell("Your password is changed.", "done")
            self.do(lambda: client.post("/api/me/password", old=v["old"],
                                        password=v["password"]), then)

    def delete_account(self):
        client = self.client
        v = client and Form(self, "Delete my account", [
            ("old", "Your &password", "password", "")],
            "This deletes your account and every shared folder you own, for everybody. "
            "It can't be undone. The files on this computer stay.",
            "Delete my account").ask()
        if v:
            def then(_):
                self.stop_sync()
                self.settings.pop("token", None)
                system.save_settings(self.settings)
                self.message("Your account is deleted.")
                self.welcome()
            self.do(lambda: client.post("/api/me/delete", old=v["old"]), then)

    # ---------- tools ----------
    def look_now(self, quiet=False):
        if not self.sync:
            return self.begin()
        self.file_seq = -1
        self.sync.wake.set()
        if not quiet:
            self.tell("Looking for changes.")

    def show_problems(self):
        ListWindow(self, "What needs your attention", "&Attention",
                   list(self.last_problems), (), "Nothing. Everything is fine.").show()

    def open_root(self):
        if self.sync:
            self.do(lambda: system.open_path(self.sync.root))

    def open_kept(self):
        if self.sync:
            self.do(lambda: system.open_path(self.sync.kept))

    def change_settings(self):
        s = self.settings
        v = Form(self, "Settings", [
            ("speak", "&Say what other people do in shared folders", "check",
             s.get("speak", True)),
            ("sounds", "Play s&ounds", "check", s.get("sounds", True)),
            ("start_with_computer", "Start by itself when the &computer starts", "check",
             s.get("start_with_computer", False))]).ask()
        if v:
            self.set(**v)
            system.start_with_computer(v["start_with_computer"])
            self.tell("Saved.")

    def home_server(self):
        mode = self.settings.get("home_server")
        if not mode:
            return self.message("The Family Sharing server does not run on this computer. "
                                "Your files are kept on the server at "
                                f"{self.settings.get('address', 'another place')}.")
        v = Form(self, "The server on this computer", [
            ("reach", "&Who can connect", [
                "Only this computer", "Other computers in my home network too",
                "Nobody: stop the server"], int(mode == "everywhere"))],
            "The address in your home network is "
            f"http://{system.home_address()}:{system.SERVER_PORT}. A firewall may have to "
            "let it through. Inside the home network, files are sent without a lock, so "
            "use this only in a network you trust.").ask()
        if not v:
            return

        def work():
            if not system.stop_server():
                raise OSError(0, "The server did not stop")
            if v["reach"] < 2 and not system.start_server(v["reach"] == 1):
                raise OSError(0, "The server did not start")

        def then(_):
            self.set(home_server=("here", "everywhere", "here")[v["reach"]])
            self.tell("The server is stopped. It starts again with Family Sharing."
                      if v["reach"] == 2 else "The server is running.", "done")
            self.look_now(quiet=True)
        self.do(work, then, "Working on the server.")

    def guide(self):
        try:
            with open(os.path.join(system.SHARED, "GUIDE.txt"), encoding="utf-8") as f:
                words = f.read()
        except OSError:
            words = "The guide is missing."
        with wx.Dialog(self, title="Family Sharing guide",
                       style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as d:
            s = wx.BoxSizer(wx.VERTICAL)
            s.Add(wx.StaticText(d, label="&Guide"), 0, wx.ALL, 8)
            box = wx.TextCtrl(d, value=words, size=(700, 480),
                              style=wx.TE_MULTILINE | wx.TE_READONLY)
            s.Add(box, 1, wx.EXPAND | wx.ALL, 8)
            s.Add(wx.Button(d, wx.ID_CANCEL, "Close"), 0, wx.ALL, 8)
            d.SetSizerAndFit(s)
            box.SetInsertionPoint(0)
            box.SetFocus()
            name_boxes()
            d.ShowModal()

    def about(self):
        self.message(f"Family Sharing {VERSION}. Shared folders for Sona people, on Sona and "
                     "on Windows.\nCopyright 2026 Carol and Josh (jhdrummer3).\nFree "
                     "software under the GNU Affero General Public License, version 3 "
                     "or later. The source is at github.com/sona-groop/family-sharing.",
                     "About Family Sharing")


def main():
    only_one = system.OnlyOne()
    if not only_one.first:
        only_one.ask_to_show()
        return
    app = wx.App()
    app.SetAppName("family-sharing")
    window = Window(only_one, "--background" in sys.argv)
    app.SetTopWindow(window)
    app.MainLoop()


if __name__ == "__main__":
    main()
