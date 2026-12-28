"""What differs between Sona and Windows: folders, speech, sounds, opening
files, and starting with the computer.

Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from urllib.parse import quote, urlencode

from . import api

WINDOWS = sys.platform == "win32"
HERE = os.path.dirname(os.path.realpath(__file__))
SHARED = os.path.join(HERE, "..", "data")
SERVER_PORT = int(os.environ.get("FAMILY_SHARING_PORT", 8490))
# Kinds of files that can run something when they are opened.
PROGRAMS = {".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".vbs", ".js",
            ".jse", ".wsf", ".hta", ".lnk", ".url", ".reg", ".jar", ".desktop",
            ".sh", ".py", ".pyw", ".appimage", ".run", ".cpl", ".pif", ".vbe",
            ".msc", ".chm", ".iso", ".application"}


def folder(kind):
    if WINDOWS:
        path = os.path.join(os.environ.get("LOCALAPPDATA")
                            or os.path.expanduser("~\\AppData\\Local"),
                            "Family Sharing Data")
    elif kind == "config":
        path = os.path.join(os.environ.get("XDG_CONFIG_HOME")
                            or os.path.expanduser("~/.config"), "family-sharing")
    else:
        path = os.path.join(os.environ.get("XDG_DATA_HOME")
                            or os.path.expanduser("~/.local/share"), "family-sharing")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def load_settings():
    try:
        with open(os.path.join(folder("config"), "settings.json"),
                  encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data):
    path = os.path.join(folder("config"), "settings.json")
    fd = os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(path + ".new", path)


class OnlyOne:
    """One Family Sharing at a time. A second one asks the first to show itself."""

    def __init__(self):
        self.ask = os.path.join(folder("data"), "show-the-window")
        self.end = os.path.join(folder("data"), "quit-please")   # the installer
        self.file = open(os.path.join(folder("data"), "running.lock"), "a+")
        try:
            if WINDOWS:
                import msvcrt
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.first = True
            self.asked(self.end)              # an old request means nothing
        except OSError:
            self.first = False

    def ask_to_show(self):
        open(self.ask, "w").close()

    @staticmethod
    def asked(path):
        try:
            os.unlink(path)
            return True
        except OSError:
            return False


# ---------- speech and sounds ----------
_nvda = None


def say(words):
    """Says something the screen reader would not say by itself."""
    global _nvda
    if WINDOWS:
        if _nvda is None:
            try:
                _nvda = ctypes.WinDLL(os.path.join(HERE, "nvdaControllerClient.dll"))
            except OSError:
                _nvda = False
        if _nvda and _nvda.nvdaController_testIfRunning() == 0:
            _nvda.nvdaController_speakText(ctypes.c_wchar_p(words))
    else:
        run_quietly(["spd-say", "-P", "message", "--", words])


def play(name):
    path = os.path.join(SHARED, "sounds", name + ".wav")
    if WINDOWS:
        import winsound
        try:
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC
                               | winsound.SND_NODEFAULT)
        except RuntimeError:
            pass
    else:
        run_quietly(["pw-play", path])


def run_quietly(command):
    try:
        subprocess.Popen(command, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except OSError:
        return False


def open_path(path):
    if WINDOWS:
        os.startfile(path)
    elif not run_quietly(["xdg-open", path]):
        raise OSError("There is no program to open it with")


def write_email(to, subject, words):
    """Opens a new email in the person's mail program. They press Send."""
    if WINDOWS:
        os.startfile(f"mailto:{quote(to)}?" + urlencode(
            {"subject": subject, "body": words.replace("\n", "\r\n")},
            quote_via=quote))
        return True
    return run_quietly(["xdg-email", "--utf8", "--subject", subject, "--body", words,
                        to])


def is_program(name):
    return os.path.splitext(name)[1].lower() in PROGRAMS


# ---------- starting with the computer ----------
def command():
    """How to start this app again."""
    if WINDOWS:
        exe = os.path.normpath(os.path.join(HERE, "..", "..", "FamilySharing.exe"))
        return [exe] if os.path.exists(exe) else [sys.executable, "-m", "family_sharing"]
    found = shutil.which("family-sharing")
    return [found if found and "/nix/store" not in found else
            os.environ.get("FAMILY_SHARING_COMMAND") or found or "family-sharing"]


def start_with_computer(on):
    if WINDOWS:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows"
                              r"\CurrentVersion\Run") as k:
            if on:
                winreg.SetValueEx(k, "Family Sharing", 0, winreg.REG_SZ,
                                  subprocess.list2cmdline(command())
                                  + " --background")
            else:
                try:
                    winreg.DeleteValue(k, "Family Sharing")
                except OSError:
                    pass
        return
    path = os.path.join(os.environ.get("XDG_CONFIG_HOME")
                        or os.path.expanduser("~/.config"), "autostart",
                        "family-sharing.desktop")
    if on:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Family Sharing\n"
                    f'Exec="{command()[0]}" --background\nTerminal=false\n')
    elif os.path.exists(path):
        os.unlink(path)


# ---------- a server on this computer ----------
def server_folder():
    return os.path.join(folder("data"), "server")


def setup_code():
    try:
        with open(os.path.join(server_folder(), "setup-code.txt")) as f:
            return f.read().strip()
    except OSError:
        return ""


def server_running():
    try:
        return bool(api.Client(f"http://127.0.0.1:{SERVER_PORT}").hello())
    except (api.Offline, api.Refused):
        return False


def start_server(everywhere):
    """Starts the server as a program of its own, so it can go on by itself."""
    if server_running():
        return True
    os.makedirs(server_folder(), mode=0o700, exist_ok=True)
    line = [sys.executable, os.path.join(HERE, "server.py"), "--quiet", "--host",
            "0.0.0.0" if everywhere else "127.0.0.1", "--port", str(SERVER_PORT),
            "--data", server_folder()]
    more = ({"creationflags": 0x08000000 | 0x00000200} if WINDOWS else
            {"start_new_session": True})
    with open(os.path.join(server_folder(), "log.txt"), "w") as log:
        subprocess.Popen(line, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         **more)
    for _ in range(60):
        time.sleep(0.25)
        if server_running():
            return True
    return False


def stop_server():
    """Asks the server to stop. It looks for this file every second."""
    open(os.path.join(server_folder(), "stop-please"), "w").close()
    for _ in range(40):
        time.sleep(0.25)
        if not server_running():
            return True
    return False


def home_address():
    """The address of this computer in the home network."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))        # nothing is sent
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"
