"""Invitations by email: the words, sending them, and the pages where people
answer.

Honey Bun. Copyright (C) 2026 Carol and Josh (jhdrummer3).
AGPL-3.0-or-later.
"""
import html
import ipaddress
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

APP = "https://github.com/sona-groop/honey-bun/releases/latest"
MAY = {"edit": "You can look at the files and change them.",
       "view": "You can look at the files."}
ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]{1,63}"
                     r"(\.[A-Za-z0-9-]{1,63})+")


def tidy(address):
    """An email address, or ValueError."""
    address = str(address).strip()
    if len(address) > 200 or not ADDRESS.fullmatch(address):
        raise ValueError("That is not an email address.")
    return address.lower()


def invitation(inviter, folder, role, server, code, days):
    """(subject, words, link) of an invitation."""
    link = f"{server.rstrip('/')}/i/{code}"
    what = f"the folder {folder}" if folder else "files"
    subject = (f"{inviter} wants to share {what} with you" if folder else
               f"{inviter} invites you to Honey Bun")
    words = (f"Hello,\n\n{inviter} wants to share {what} with you in Honey Bun."
             + (f" {MAY[role]}" if folder else "")
             + f"\n\nTo accept or say no, open this link:\n{link}\n\n"
             f"The link works once, within {days} days. It is only for you, so please "
             "do not pass it on.\n\nHoney Bun keeps shared folders for Sona "
             "people, on Sona and on Windows. If you did not expect this, you can "
             "ignore it.\n")
    return subject, words, link


def send(settings, to, subject, words, link="", button=""):
    """Sends one email. Raises OSError or smtplib.SMTPException."""
    m = EmailMessage()
    m["Subject"] = " ".join(subject.split())
    m["From"] = formataddr(("Honey Bun", settings["sender"]))
    m["To"] = to
    m["Date"] = formatdate()
    m["Message-ID"] = make_msgid(domain=settings["sender"].split("@")[1])
    m["Auto-Submitted"] = "auto-generated"
    m.set_content(words)
    if link:
        parts = [f"<p>{html.escape(p)}</p>".replace("\n", "<br>") for p in
                 words.strip().split("\n\n")]
        safe = html.escape(link)
        parts = [p.replace(safe, f'<a href="{safe}">{html.escape(button)}</a>')
                 for p in parts]
        m.add_alternative('<!doctype html><html lang="en"><body style="font-size:18px">'
                          + "".join(parts) + "</body></html>", subtype="html")
    host, port = settings["host"], int(settings["port"])
    if port == 465:
        smtp = smtplib.SMTP_SSL(host, port, timeout=20,
                                context=ssl.create_default_context())
    else:
        smtp = smtplib.SMTP(host, port, timeout=20)
    with smtp:
        if port != 465 and not here(host):       # never a password in the open
            smtp.starttls(context=ssl.create_default_context())
        if settings.get("user"):
            smtp.login(settings["user"], settings.get("password", ""))
        smtp.send_message(m)


def here(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


# ---------- the pages ----------
def page(title, body, problem=""):
    title = html.escape(title)
    trouble = (f'<p role="alert" class="problem">{html.escape(problem)}</p>'
               if problem else "")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>
body {{ font: 20px/1.5 sans-serif; max-width: 34em; margin: 1.5em auto; padding: 0 1em;
  color: #1a1a1a; background: #fff }}
input, button {{ font: inherit; padding: .4em .6em; margin: .2em 0 1em }}
input {{ width: 100%; box-sizing: border-box; border: 2px solid #555 }}
button {{ background: #5a2080; color: #fff; border: 2px solid #5a2080; margin-right: 1em }}
button.no {{ background: #fff; color: #5a2080 }}
.problem {{ border: 3px solid #b00020; padding: .5em }}
:focus {{ outline: 3px solid #d06000; outline-offset: 2px }}
</style></head><body><main><h1>{title}</h1>{trouble}{body}</main></body></html>
"""


def field(name, label, value="", kind="text", auto="off", about="", number=""):
    ident = name + number
    hint = f'<span id="{ident}-about">{about}</span><br>' if about else ""
    more = f' aria-describedby="{ident}-about"' if about else ""
    return (f'<label for="{ident}">{label}</label><br>{hint}<input id="{ident}" '
            f'name="{name}" type="{kind}" autocomplete="{auto}" required{more} '
            f'value="{html.escape(value)}">')


def answer_page(inviter, folder, role, account, may_join, given, problem=""):
    """Accept or say no. account: the name of the account this email address
    belongs to for certain, or nothing."""
    who = html.escape(inviter)
    what = (f"<p>{who} wants to share the folder <strong>{html.escape(folder)}</strong> "
            f"with you. {MAY[role]}</p>" if folder else
            f"<p>{who} invites you to Honey Bun.</p>")
    no = ('<h2>No, thanks</h2><form method="post"><button class="no" name="do" '
          'value="no">Say no</button></form>')
    if account:
        return page("Your invitation", what + '<form method="post"><button name="do" '
                    f'value="accept">Accept as {html.escape(account)}</button></form>'
                    + no, problem)
    new = ('<h2>I am new here</h2><form method="post">'
           + field("name", "Your name, as others see it", given.get("name", ""),
                   auto="name")
           + field("username", "Choose a user name", given.get("username", "")
                   if given.get("do") == "join" else "", auto="username",
                   about="3 to 30 letters or numbers, with no spaces.")
           + field("password", "Choose a password", kind="password",
                   auto="new-password", about="At least 10 letters. Three or four "
                   "words together work well.")
           + field("again", "The password again", kind="password", auto="new-password")
           + '<button name="do" value="join">Accept and make my account</button></form>'
           if may_join else "<p>Only people who already have an account can accept this. "
           "Ask the person who runs Honey Bun for an account.</p>")
    old = ('<h2>I have an account already</h2><form method="post">'
           + field("username", "User name", given.get("username", "")
                   if given.get("do") == "sign-in" else "", auto="username",
                   number="2")
           + field("password", "Password", kind="password", auto="current-password",
                   number="2")
           + '<button name="do" value="sign-in">Sign in and accept</button></form>'
           if folder else "")
    return page("Your invitation", what + new + old + no, problem)


def done_page(folder, server, username):
    what = (f"<p>The folder {html.escape(folder)} is shared with you now.</p>"
            if folder else "<p>You are a member of Honey Bun now.</p>")
    return page("You accepted", what + "<h2>To see the files</h2><ol><li>Get the Family "
                f'Sharing app: <a href="{APP}">Honey Bun for Sona and Windows</a>. '
                "If you have it already, the folder comes by itself. On an iPhone, "
                '<a href="../app/">open Honey Bun here</a>.</li><li>Choose Sign '
                f"in.</li><li>Address of the server: {html.escape(server)}</li><li>User "
                f"name: {html.escape(username)}</li></ol>")


def sign_up_page(given, problem=""):
    return page("Sign up for Honey Bun", "<p>Honey Bun keeps shared folders for "
                "Sona people. When you sign up, the person who runs it is asked to let "
                "you in. After that you can sign in with the app.</p><form method=\"post\">"
                + field("name", "Your name, as others see it", given.get("name", ""),
                        auto="name")
                + field("email", "Your email address", given.get("email", ""), "email",
                        "email", "Only the person who runs Honey Bun sees it.")
                + field("username", "Choose a user name", given.get("username", ""),
                        auto="username", about="3 to 30 letters or numbers, with no "
                        "spaces.")
                + field("password", "Choose a password", kind="password",
                        auto="new-password", about="At least 10 letters. Three or four "
                        "words together work well.")
                + field("again", "The password again", kind="password",
                        auto="new-password")
                + "<button>Sign up</button></form>", problem)


HOME = page("Honey Bun", "<p>Shared folders for Sona people, on Sona and on Windows."
            '</p><ul><li><a href="signup">Sign up for an account</a></li>'
            f'<li><a href="{APP}">Get the Honey Bun app</a></li></ul>'
            '<h2>On a phone</h2><p><a href="app/">Open Honey Bun in this browser</a>. On an '
            "iPhone, open this page in Safari, choose Share, then Add to Home Screen, and "
            "Honey Bun is there like an app. For Android there is also an app to "
            "install.</p>")
