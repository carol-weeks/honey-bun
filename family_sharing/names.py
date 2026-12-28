"""Which file names are allowed. The server and the app use the same rules.

Every name has to work on Sona and on Windows, and a path may never lead out
of its shared folder.

Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
"""
import unicodedata

BAD = '<>:"|?*\\'
RESERVED = {"con", "prn", "aux", "nul"} | {
    f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10)}
MARKER = ".family-sharing-folder"          # says which shared folder this is
PART = ".sona-part"                    # a download that is not finished


class BadName(ValueError):
    pass


def check_name(name):
    """One file or folder name, tidied. Raises BadName with a plain reason."""
    name = unicodedata.normalize("NFC", name)
    if not name or name in (".", ".."):
        raise BadName("A name can't be empty.")
    if len(name.encode("utf-8", "surrogatepass")) > 240:
        raise BadName("That name is too long.")
    for ch in name:
        if ch == "/" or ch in BAD:
            raise BadName(f"Names can't have the character {ch} in them, "
                          "because Windows can't store it.")
        if ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF:
            raise BadName("That name has a character in it that can't be stored.")
    if name[-1] in ". " or name[0] == " ":
        raise BadName("Names can't start with a space, or end with a space or "
                      "a full stop, because Windows can't store them.")
    if name.split(".")[0].strip().lower() in RESERVED:
        raise BadName(f"Windows keeps the name {name} for itself. "
                      "Please choose another.")
    return name


def check_path(path):
    """A path inside a shared folder, with / between the parts."""
    if not isinstance(path, str):
        raise BadName("The path must be text.")
    out = "/".join(check_name(p) for p in path.split("/"))
    if len(out) > 1000:
        raise BadName("That path is too long.")
    return out


def key(path):
    """Two paths with the same key are the same file on Windows."""
    return unicodedata.normalize("NFC", path.casefold())


def ignored(name):
    """Files that programs and systems make for themselves."""
    low = name.lower()
    return (name == MARKER or low.endswith(PART) or low.startswith("~$")
            or low.startswith(".~lock.") or low.startswith(".trash-")
            or low in ("thumbs.db", "desktop.ini", ".ds_store", ".directory"))


def size_words(n):
    if n < 1000:
        return f"{n} byte{'' if n == 1 else 's'}"
    for unit in ("KB", "MB", "GB", "TB"):
        n /= 1000
        if n < 1000 or unit == "TB":
            return f"{n:.1f}".removesuffix(".0") + " " + unit
