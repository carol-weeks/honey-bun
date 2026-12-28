"""Talks to a Family Sharing server.

Family Sharing. Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
"""
import hashlib
import http.client
import ipaddress
import json
import os
import ssl
from urllib.parse import quote, urlencode, urlsplit

from . import names


class Offline(Exception):
    """The server can't be reached."""


class Refused(Exception):
    """The server said no, with a plain reason."""

    def __init__(self, status, message, code=""):
        super().__init__(message)
        self.status, self.code = status, code


class Changed(Exception):
    """The file changed while it was being read or sent."""


def private_host(host):
    """This computer, or one in the same home."""
    if host == "localhost" or host.endswith(".local") or "." not in host + (
            "." if ":" in host else ""):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def tidy_address(address):
    """The address as the app uses it. Raises ValueError with a reason."""
    address = address.strip().rstrip("/")
    if not address:
        raise ValueError("Please type the address of the Family Sharing server.")
    if "://" not in address:
        host = urlsplit("//" + address).hostname or ""
        address = ("http://" if private_host(host) else "https://") + address
    u = urlsplit(address)
    try:
        port = u.port
    except ValueError:
        raise ValueError("That address is not right.") from None
    if u.scheme not in ("http", "https") or not u.hostname or u.username:
        raise ValueError("That address is not right.")
    if u.scheme == "http" and not private_host(u.hostname):
        raise ValueError("That address starts with http, so other people could "
                         "read your password and files on the way. Use an address "
                         "that starts with https.")
    host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    return f"{u.scheme}://{host}{f':{port}' if port else ''}{u.path}"


def tls():
    context = ssl.create_default_context()
    try:                        # Windows does not have every certificate yet
        import certifi
        context.load_verify_locations(certifi.where())
    except ImportError:
        pass
    return context


class Client:
    def __init__(self, address, token=""):
        self.address = tidy_address(address)
        self.token = token

    def connect(self, timeout):
        u = urlsplit(self.address)
        if u.scheme == "https":
            return http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout,
                                               context=tls()), u.path
        return http.client.HTTPConnection(u.hostname, u.port, timeout=timeout), u.path

    def request(self, method, path, body=None, headers=None, timeout=60, into=None):
        """The answer as a dict, or, with into, written to that open file."""
        headers = dict(headers or {})
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        conn = None
        try:
            conn, start = self.connect(timeout)
            conn.request(method, start + path, body, headers)
            r = conn.getresponse()
            if r.status == 200 and into:
                seen, count = hashlib.sha256(), 0
                while chunk := r.read(1 << 20):
                    seen.update(chunk)
                    into.write(chunk)
                    count += len(chunk)
                if r.headers.get("Content-Length") != str(count):
                    raise Offline("The connection was cut.")
                return seen.hexdigest()
            raw = r.read(64 << 20)
        except (OSError, http.client.HTTPException) as e:
            if isinstance(e, ssl.SSLCertVerificationError):
                raise Offline("The server could not prove who it is, so nothing "
                              "was sent.") from e
            raise Offline("The Family Sharing server did not answer.") from e
        finally:
            if conn:
                conn.close()
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            raise Offline("There is no Family Sharing server at that address.") from None
        if r.status != 200:
            raise Refused(r.status, str(data.get("error", "The server said no.")),
                          str(data.get("code", "")))
        return data

    def get(self, path, /, timeout=60, **query):
        return self.request("GET", path + ("?" + urlencode(query, quote_via=quote)
                                           if query else ""), timeout=timeout)

    def post(self, path, /, **body):
        return self.request("POST", path, json.dumps(body),
                            {"Content-Type": "application/json"})

    def delete(self, path):
        return self.request("DELETE", path)

    def hello(self):
        data = self.get("/api/hello", timeout=15)
        if data.get("app") != "family-sharing":
            raise Offline("There is no Family Sharing server at that address.")
        return data

    def upload(self, fid, path, local, base, sha=None):
        """Sends a file. Returns (revision, sha, size, mtime_ns)."""
        before = os.stat(local)
        sha = sha or file_sha(local)
        query = {"path": path, "base": base, "mtime": before.st_mtime}
        if before.st_size > 1 << 20:
            self.get(f"/api/folders/{fid}/room", path=path, base=base,
                     size=before.st_size)
        with open(local, "rb") as f:
            if os.fstat(f.fileno()).st_size != before.st_size:
                raise Changed
            data = self.request(
                "PUT", f"/api/folders/{fid}/file?" + urlencode(query, quote_via=quote),
                f, {"X-Sha256": sha, "Content-Length": str(before.st_size)},
                timeout=300)
        return data["rev"], sha, before.st_size, before.st_mtime_ns

    def download(self, fid, path, into):
        """Writes the file into an open file and returns its sha."""
        return self.request("GET", f"/api/folders/{fid}/file?"
                            + urlencode({"path": path}, quote_via=quote),
                            into=into, timeout=300)


def file_sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def tidy_file_name(name):
    """A name for a file that is being added, or BadName."""
    return names.check_name(name)
