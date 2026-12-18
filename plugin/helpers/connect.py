"""Plexarm — `/plexarm:connect`: sign the plugin in, once, in the browser.

Started by `helpers/plexarm-connect`. It checks this computer can sign in (curl
and a lock tool at fixed paths, a browser that can open here), opens the browser
at Plexarm's `/authorize`, and waits up to `WAIT_SECONDS` on a one-shot
listener on 127.0.0.1. It hands the code to `plexarm-auth redeem` on stdin and
prints no code, verifier or key. `plexarm-connect remove-token` removes a stored
token, after the person said yes. On Windows the plugin uses a token.

Exit status: 0 signed in (or the token removed) · 2 this computer cannot sign
in here · 3 the connection was not approved · 4 the sign-in did not finish ·
5 a tool the sign-in needs is missing · 6 the sign-in or the token
was not stored or removed, or Plexarm did not accept the sign-in · 7 this
Claude Code is too old to keep the sign-in working.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import select
import socket
import subprocess
import sys
import time
import urllib.parse

# Fixed in this file.
ISSUER = "https://api.plexarm.com"
AUTHORIZE_ENDPOINT = "https://api.plexarm.com/authorize"
RESOURCE = "https://api.plexarm.com/mcp"
CLIENT_ID = "https://plexarm.com/oauth/plugin-client.json"
SCOPE = "mcp"

LOOPBACK_HOST = "127.0.0.1"
CALLBACK_PATH = "/callback"

#: How long the whole sign-in may take, from the browser opening.
WAIT_SECONDS = 300.0
#: How long one connection to the listener has to send its request line.
REQUEST_SECONDS = 5.0
#: The most one request may send before it is refused.
MAX_REQUEST_BYTES = 8192
#: Callbacks that do not belong to this sign-in, before it gives up.
MAX_FORGED = 5

#: `plexarm-auth redeem` exchanges the code at `/token`; `whoami` asks who.
REDEEM_TIMEOUT_SECONDS = 20.0
WHOAMI_TIMEOUT_SECONDS = 10.0
STATUS_TIMEOUT_SECONDS = 3.0
BROWSER_TIMEOUT_SECONDS = 5.0

#: Fixed paths, not looked up through PATH.
CURL = "/usr/bin/curl"
LOCK_TOOLS = ("/usr/bin/lockf", "/usr/bin/flock", "/bin/flock")
OPEN_MACOS = "/usr/bin/open"
OPEN_LINUX = "/usr/bin/xdg-open"

EXIT_OK = 0
EXIT_NO_SIGN_IN_HERE = 2
EXIT_DENIED = 3
EXIT_NOT_FINISHED = 4
EXIT_MISSING_TOOL = 5
EXIT_REFUSED = 6
EXIT_CLIENT_TOO_OLD = 7

# What it says to the person.
LINES = {
    # P1 is printed by `plexarm-connect`, which runs before Python does.
    "P2": (
        "The plugin's sign-in needs curl and a file-lock tool (lockf or flock), and this computer is "
        "missing one. The Plexarm tools can still connect through Claude Code's own sign-in: "
        "type /mcp, choose plexarm, then Authenticate."
    ),
    "N1": (
        "The plugin cannot open a browser here, so it cannot sign in. "
        "Use a token from plexarm.com/me/tokens instead."
    ),
    "W1": (
        "On Windows the plugin uses a token. Create one at plexarm.com/me/tokens and store it in the "
        "file .config\\plexarm\\token in your user folder. Ask Claude for the PowerShell command that stores it."
    ),
    "O1": (
        "A browser window opened at plexarm.com. Sign in there if asked, then approve the connection. "
        "If no window opened, open this address in a browser on this computer: {url}"
    ),
    "D1": "The connection was not approved. Type /plexarm:connect to try again.",
    "V1": "This version of Claude Code is too old for the plugin's sign-in, so nothing was signed in. Update Claude Code, then type /plexarm:connect again.",
    "X1": "The sign-in did not finish. Type /plexarm:connect to try again.",
    "R1": "Plexarm did not accept the sign-in. Type /plexarm:connect to try again.",
    # K1, then one K1_FOUND per plexarm-auth note, then K1_END.
    "K1": "The plugin could not open the place where it keeps its sign-in, so it did not sign in.",
    "K1_FOUND": "What the plugin found: {note}",
    "K1_END": (
        "If a line above names a fix, do that. If your login keyring or Keychain is locked, unlock it. "
        "Then type /plexarm:connect to try again."
    ),
    "S1": "Signed in to Plexarm as {person}, in {account}.",
    "S1_UNNAMED": "Signed in to Plexarm.",
    # S2: Reconnect runs the header helper again, which picks up the new sign-in.
    "S2": "To connect the Plexarm tools in this session, type /mcp, choose plexarm, then Reconnect. Do not choose Authenticate.",
    "T1": (
        "A Plexarm token is also stored on this computer. The plugin now uses its sign-in. "
        "Remove the token from this computer?"
    ),
    "T2": (
        "The token was removed from this computer. It is not revoked. "
        "To revoke it, go to plexarm.com/me/tokens."
    ),
    "T_ABSENT": "No Plexarm token is stored on this computer.",
    "T_FAILED": "The token could not be removed from this computer. Ask Claude to show you how to remove it by hand.",
}

#: The browser is answered once the sign-in's outcome is known.
PAGES = {
    "signed_in": "You are signed in to Plexarm. You can close this tab and go back to Claude Code.",
    "denied": "The connection was not approved. You can close this tab.",
    "refused": "Plexarm did not accept the sign-in. You can close this tab and go back to Claude Code.",
    "not_finished": "The sign-in did not finish. You can close this tab and go back to Claude Code.",
    "forged": "This sign-in link does not belong to this Claude Code session.",
}


def say(key: str, **values: str) -> None:
    sys.stdout.write(LINES[key].format(**values) + "\n")
    sys.stdout.flush()


# PKCE and state
def new_verifier() -> str:
    """64 characters of the PKCE verifier alphabet."""
    return secrets.token_urlsafe(48)


def challenge(verifier: str) -> str:
    """S256: base64url(sha256(verifier)), no padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def new_state() -> str:
    """43 characters."""
    return secrets.token_urlsafe(32)


def authorize_url(redirect_uri: str, state: str, code_challenge: str) -> str:
    query = urllib.parse.urlencode(
        [
            ("response_type", "code"),
            ("client_id", CLIENT_ID),
            ("redirect_uri", redirect_uri),
            ("code_challenge", code_challenge),
            ("code_challenge_method", "S256"),
            ("state", state),
            ("resource", RESOURCE),
            ("scope", SCOPE),
        ]
    )
    return f"{AUTHORIZE_ENDPOINT}?{query}"


# Where it can run
# The oldest Claude Code the sign-in works on. An older one does not run the header
# helper again when a sign-in key has expired, so it cannot stay signed in.
# The version is read from `AI_AGENT`, or from the file or package named in
# `CLAUDE_CODE_EXECPATH`. Nothing is run. If none names a version, nothing is refused.
MIN_CLAUDE_CODE = (2, 1, 248)
_AGENT_VERSION = re.compile(r"^claude-code_(\d{1,4})-(\d{1,4})-(\d{1,6})(?:_|$)")
_DOTTED_VERSION = re.compile(r"^(\d{1,4})\.(\d{1,4})\.(\d{1,6})$")


def claude_code_version(environ) -> tuple[int, int, int] | None:
    """The running Claude Code's version, or None when it cannot be read."""
    found = _AGENT_VERSION.match(environ.get("AI_AGENT") or "")
    execpath = environ.get("CLAUDE_CODE_EXECPATH") or ""
    if not found:
        found = _DOTTED_VERSION.match(os.path.basename(execpath))
    if not found and os.path.isabs(execpath):
        # npm: the entry point is `<package>/bin/claude.exe`, the manifest one up.
        found = _DOTTED_VERSION.match(_npm_version(os.path.dirname(os.path.dirname(execpath))))
    if not found:
        return None
    major, minor, patch = (int(part) for part in found.groups())
    return major, minor, patch


def _npm_version(folder: str) -> str:
    """The version in an npm install's `package.json`, if it names Claude Code's own package."""
    import json as _json

    path = os.path.join(folder, "package.json")
    try:
        if 256 * 1024 < os.path.getsize(path):
            return ""
        manifest = _json.loads(__import__("pathlib").Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(manifest, dict) or manifest.get("name") != "@anthropic-ai/claude-code":
        return ""
    version = manifest.get("version")
    return version if isinstance(version, str) else ""


def claude_code_too_old(environ) -> bool:
    """True only when the version was read and is below `MIN_CLAUDE_CODE`."""
    version = claude_code_version(environ)
    return version is not None and version < MIN_CLAUDE_CODE


def on_windows() -> bool:
    return os.name == "nt" or sys.platform == "win32"


def no_browser_here(environ, platform: str) -> bool:
    """True in an SSH session, or on Linux with no display."""
    if environ.get("SSH_CONNECTION") or environ.get("SSH_TTY"):
        return True
    if platform == "darwin":
        return False
    return not (environ.get("DISPLAY") or environ.get("WAYLAND_DISPLAY"))


def missing_tool(exists=os.path.exists) -> bool:
    """True when `curl` or a lock tool is missing from its fixed path."""
    return not exists(CURL) or not any(exists(tool) for tool in LOCK_TOOLS)


def _home() -> str:
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError, OSError):
        return "/"


def open_browser(url: str, platform: str, environ) -> None:
    """Open `url` with the system's opener, not Python's `webbrowser`.
    A failure is fine: the address is printed too."""
    if platform == "darwin":
        command = [OPEN_MACOS, url]
        env = {"PATH": "/usr/bin:/bin", "HOME": _home()}
    else:
        command = [OPEN_LINUX, url]
        env = {"PATH": "/usr/bin:/bin", "HOME": _home()}
        for name in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
            if environ.get(name):
                env[name] = environ[name]
    try:
        subprocess.run(  # noqa: S603 - absolute path, no shell, fixed argv; the URL holds no secret
            command,
            env=env,
            timeout=BROWSER_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


# The one-shot listener
class Callback:
    """What the callback carried, once its `state` and `iss` matched."""

    def __init__(self, code: str | None, error: str | None):
        self.code = code
        self.error = error


_CODE = re.compile(r"^[A-Za-z0-9._~-]{1,512}$")


def _response(status: str, text: str) -> bytes:
    body = (
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>Plexarm</title></head>"
        f"<body style=\"font-family:system-ui,sans-serif;margin:3rem\"><p>{text}</p></body></html>"
    ).encode("utf-8")
    head = (
        f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n"
    ).encode("ascii")
    return head + body


def _read_request_line(conn: socket.socket, deadline: float) -> str | None:
    """The request line, or None: more than `MAX_REQUEST_BYTES` before it
    ended, nothing within `REQUEST_SECONDS`, or not ASCII."""
    buffer = b""
    while b"\r\n" not in buffer and b"\n" not in buffer:
        left = deadline - time.monotonic()
        if left <= 0:
            return None
        conn.settimeout(left)
        try:
            chunk = conn.recv(1024)
        except (OSError, socket.timeout):
            return None
        if not chunk:
            return None
        buffer += chunk
        if MAX_REQUEST_BYTES < len(buffer):
            return None
    line = buffer.split(b"\n", 1)[0].rstrip(b"\r")
    if MAX_REQUEST_BYTES < len(line):
        return None
    try:
        return line.decode("ascii")
    except UnicodeDecodeError:
        return None


def match(line: str | None, state: str) -> Callback | None:
    """A `Callback` when `line` is `GET /callback?…` with this sign-in's `state`
    and Plexarm's `iss`; otherwise None."""
    if not line:
        return None
    parts = line.split(" ")
    if len(parts) != 3 or parts[0] != "GET" or not parts[2].startswith("HTTP/"):
        return None
    target = urllib.parse.urlsplit(parts[1])
    if target.path != CALLBACK_PATH:
        return None
    try:
        query = urllib.parse.parse_qs(target.query, keep_blank_values=True, strict_parsing=False, max_num_fields=16)
    except ValueError:
        return None
    states = query.get("state", [])
    issuers = query.get("iss", [])
    if len(states) != 1 or len(issuers) != 1:
        return None
    if not hmac.compare_digest(states[0].encode("utf-8"), state.encode("utf-8")):
        return None
    if not hmac.compare_digest(issuers[0].encode("utf-8"), ISSUER.encode("utf-8")):
        return None
    codes = query.get("code", [])
    errors = query.get("error", [])
    code = codes[0] if len(codes) == 1 and _CODE.match(codes[0]) else None
    error = errors[0] if len(errors) == 1 else None
    return Callback(code, error)


def bind_listener() -> socket.socket:
    """`127.0.0.1`, a port the system chooses, a backlog of one."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind((LOOPBACK_HOST, 0))
    listener.listen(1)
    return listener


def wait_for_callback(listener: socket.socket, state: str, deadline: float):
    """Serve the listener until the right callback, `MAX_FORGED` wrong ones, or
    `deadline`. Returns `("callback", cb, conn)`, `("forged", None, None)` or
    `("timeout", None, None)`. The right callback closes the listener, and its
    connection is handed back unanswered (see `answer_browser`).
    """
    forged = 0
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            return "timeout", None, None
        try:
            ready, _, _ = select.select([listener], [], [], left)
        except (OSError, ValueError):
            return "timeout", None, None
        if not ready:
            return "timeout", None, None
        try:
            conn, _peer = listener.accept()
        except OSError:
            continue
        handed_back = False
        try:
            line = _read_request_line(conn, time.monotonic() + REQUEST_SECONDS)
            callback = match(line, state)
            if callback is not None:
                listener.close()
                handed_back = True
                return "callback", callback, conn
            forged += 1
            try:
                conn.sendall(_response("400 Bad Request", PAGES["forged"]))
            except OSError:
                pass
        finally:
            if not handed_back:
                try:
                    conn.close()
                except OSError:
                    pass
        if forged >= MAX_FORGED:
            return "forged", None, None


def answer_browser(conn: socket.socket | None, page: str) -> None:
    """Tell the browser how the sign-in ended, and close its connection."""
    if conn is None:
        return
    try:
        conn.settimeout(REQUEST_SECONDS)
        conn.sendall(_response("200 OK", PAGES[page]))
    except OSError:
        pass
    finally:
        try:
            conn.close()
        except OSError:
            pass


# The auth program
def _auth_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "plexarm-auth")


def _auth_env() -> dict:
    env = {"PATH": "/usr/bin:/bin"}
    getuid = getattr(os, "getuid", None)
    if getuid is not None:
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path=/run/user/{getuid()}/bus"
    return env


def _first_line(text: str | None) -> list[str]:
    lines = (text or "").strip().splitlines()
    return lines[0].split() if lines else []


#: Passes on at most MAX_NOTES `plexarm:` notes that plexarm-auth printed.
MAX_NOTES = 3
MAX_NOTE_CHARS = 2 * 4096 + 200
_NOTE = re.compile(r"^plexarm: ([ -~]{1,%d})$" % MAX_NOTE_CHARS)
_KEY_SHAPE = re.compile(r"plx[a-z]?_")


def auth_notes(stderr: str | None) -> list[str]:
    """The note lines plexarm-auth printed, without their prefix, in order,
    each once."""
    notes: list[str] = []
    for line in (stderr or "").splitlines():
        found = _NOTE.match(line.rstrip("\r"))
        if not found or _KEY_SHAPE.search(found.group(1)):
            continue
        if found.group(1) not in notes:
            notes.append(found.group(1))
        if len(notes) == MAX_NOTES:
            break
    return notes


def redeem(code: str, verifier: str, redirect_uri: str) -> tuple[str, list[str]]:
    """`(answer, notes)`: `ok`, `refused`, `unreadable` (the store cannot be
    read; no code was exchanged) or `unavailable`, with plexarm-auth's notes.
    The code and the verifier go on stdin."""
    command = ["/bin/sh", _auth_path(), "redeem"]
    try:
        completed = subprocess.run(  # noqa: S603 - absolute path, no shell, fixed argv
            command,
            input=f"{code} {verifier} {redirect_uri}\n",
            capture_output=True,
            text=True,
            timeout=REDEEM_TIMEOUT_SECONDS,
            env=_auth_env(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unavailable", []
    notes = auth_notes(completed.stderr)
    words = _first_line(completed.stdout) if completed.returncode == 0 else []
    if words == ["none", "unreadable"]:
        return "unreadable", notes
    if len(words) == 1 and words[0] in ("ok", "refused", "unavailable"):
        return words[0], notes
    return "unavailable", notes


def whoami() -> tuple[str, str] | None:
    """`(account, person)` for the new sign-in, or None."""
    command = ["/bin/sh", _auth_path(), "whoami"]
    try:
        completed = subprocess.run(  # noqa: S603 - absolute path, no shell, fixed argv
            command,
            capture_output=True,
            text=True,
            timeout=WHOAMI_TIMEOUT_SECONDS,
            env=_auth_env(),
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    words = _first_line(completed.stdout) if completed.returncode == 0 else []
    alias = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
    if len(words) == 2 and words[0] != "none" and all(alias.match(w) for w in words):
        return words[0], words[1]
    return None


def token_also_stored() -> bool:
    """Whether `plexarm-auth has-token` reports a token beside the sign-in."""
    command = ["/bin/sh", _auth_path(), "has-token"]
    try:
        completed = subprocess.run(  # noqa: S603 - absolute path, no shell, fixed argv
            command,
            capture_output=True,
            text=True,
            timeout=STATUS_TIMEOUT_SECONDS,
            env=_auth_env(),
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0 and _first_line(completed.stdout) == ["yes"]


def remove_token() -> int:
    """`plexarm-connect remove-token`: only after the person said yes."""
    command = ["/bin/sh", _auth_path(), "remove-token"]
    try:
        completed = subprocess.run(  # noqa: S603 - absolute path, no shell, fixed argv
            command,
            capture_output=True,
            text=True,
            timeout=STATUS_TIMEOUT_SECONDS * 3,
            env=_auth_env(),
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        say("T_FAILED")
        return EXIT_REFUSED
    words = _first_line(completed.stdout) if completed.returncode == 0 else []
    if words == ["removed"]:
        say("T2")
        return EXIT_OK
    if words == ["absent"]:
        say("T_ABSENT")
        return EXIT_OK
    say("T_FAILED")
    return EXIT_REFUSED


# The run
def connect(environ, platform: str, opener=open_browser) -> int:
    if on_windows():
        say("W1")
        return EXIT_NO_SIGN_IN_HERE
    if missing_tool():
        say("P2")
        return EXIT_MISSING_TOOL
    if claude_code_too_old(environ):
        say("V1")
        return EXIT_CLIENT_TOO_OLD
    if no_browser_here(environ, platform):
        say("N1")
        return EXIT_NO_SIGN_IN_HERE

    verifier = new_verifier()
    state = new_state()
    listener = bind_listener()
    browser = None
    try:
        redirect_uri = f"http://{LOOPBACK_HOST}:{listener.getsockname()[1]}{CALLBACK_PATH}"
        url = authorize_url(redirect_uri, state, challenge(verifier))
        deadline = time.monotonic() + WAIT_SECONDS
        opener(url, platform, environ)
        say("O1", url=url)
        outcome, callback, browser = wait_for_callback(listener, state, deadline)
    finally:
        listener.close()

    try:
        if outcome != "callback" or callback is None:
            say("X1")
            return EXIT_NOT_FINISHED
        if callback.error == "access_denied":
            answer_browser(browser, "denied")
            say("D1")
            return EXIT_DENIED
        if callback.error is not None or callback.code is None:
            answer_browser(browser, "refused")
            say("R1")
            return EXIT_REFUSED

        answer, notes = redeem(callback.code, verifier, redirect_uri)
        del verifier
        if answer != "ok":
            answer_browser(browser, "refused" if answer == "refused" else "not_finished")
            say({"refused": "R1", "unreadable": "K1"}.get(answer, "X1"))
            if answer == "unreadable":
                # plexarm-auth's notes name the repair.
                for note in notes:
                    say("K1_FOUND", note=note)
                say("K1_END")
            return EXIT_REFUSED
        answer_browser(browser, "signed_in")
        browser = None
    finally:
        answer_browser(browser, "not_finished")

    who = whoami()
    if who is not None:
        say("S1", account=who[0], person=who[1])
    else:
        say("S1_UNNAMED")
    say("S2")
    if token_also_stored():
        say("T1")
    return EXIT_OK


def main(argv: list[str]) -> int:
    try:
        if argv[1:2] == ["remove-token"]:
            if on_windows():
                say("W1")
                return EXIT_NO_SIGN_IN_HERE
            return remove_token()
        return connect(os.environ, sys.platform)
    except KeyboardInterrupt:
        say("X1")
        return EXIT_NOT_FINISHED
    except Exception:  # noqa: BLE001 - one sentence, never a traceback
        say("X1")
        return EXIT_NOT_FINISHED


if __name__ == "__main__":
    sys.exit(main(sys.argv))
