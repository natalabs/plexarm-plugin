#!/bin/sh
""":"
exec /bin/sh "${0%/*}/python.sh" "$0" "$@"

Plexarm — the SessionStart due notice.

On a new session it asks Plexarm what is waiting on you and may add a short note. It can also tell Plexarm when you were told and whether Claude Code reports someone there, so later sessions can show what is new. Switching it off stops both.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import threading
import time


# ─────────────────────────────────────────────────────────────────────────────
# THE CREDENTIAL, through the shared resolver in `plexarm_credential.py`.
#
# The import is wrapped and the same lookup order repeated below it, so that a
# broken install never turns into a failing hook. Keep this copy reading in the
# same order as the module.
# ─────────────────────────────────────────────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from plexarm_credential import (  # noqa: E402
        STORE_SERVICE,
        TOKEN_ENV,
        resolve_token,
        resolve_token_with_source,
        store_token,
    )
except BaseException:  # noqa: BLE001 - a hook must not fail on its own imports
    import subprocess as _subprocess

    TOKEN_ENV = "PLEXARM_TOKEN"
    STORE_SERVICE = "plexarm-api-token"
    STORE_FILE = ".config/plexarm/token"
    STORE_TIMEOUT_SECONDS = 3.0
    _FALLBACK_STORE = {"read": True}

    def store_token():  # type: ignore[misc]
        _FALLBACK_STORE["read"] = True
        if os.name == "nt":
            # The helper the MCP tools use, by fixed paths; see plexarm_credential.
            helper = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "helpers", "plexarm-headers.ps1"
            )
            try:
                completed = _subprocess.run(  # noqa: S603 - absolute path, no shell
                    [
                        "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe",
                        "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-File", helper, "-TokenOnly",
                    ],  # fmt: skip
                    capture_output=True,
                    text=True,
                    timeout=8.0,
                    env={"SystemRoot": "C:\\Windows"},
                    stdin=_subprocess.DEVNULL,
                    check=False,
                )
            except (OSError, _subprocess.SubprocessError):
                completed = None
            if completed is None or completed.returncode != 0:
                _FALLBACK_STORE["read"] = False
                return None
            return completed.stdout.strip() or None
        command = None
        if os.path.exists("/usr/bin/security"):
            command = ["/usr/bin/security", "find-generic-password", "-s", STORE_SERVICE, "-w"]
        elif os.path.exists("/usr/bin/secret-tool"):
            command = ["/usr/bin/secret-tool", "lookup", "service", STORE_SERVICE]
        if command is not None:
            try:
                completed = _subprocess.run(  # noqa: S603 - absolute path, no shell
                    command,
                    capture_output=True,
                    text=True,
                    timeout=STORE_TIMEOUT_SECONDS,
                    env={
                        "PATH": "/usr/bin:/bin",
                        "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{os.getuid()}/bus",
                    },
                    stdin=_subprocess.DEVNULL,
                    check=False,
                )
            except (OSError, _subprocess.SubprocessError):
                completed = None
            if completed is not None and completed.returncode == 0 and completed.stdout.strip():
                return completed.stdout.strip()
        try:
            import pwd

            home = pwd.getpwuid(os.getuid()).pw_dir
        except (ImportError, KeyError, OSError):
            home = None
        if not home:
            if command is None:
                _FALLBACK_STORE["read"] = False
            return None
        path = os.path.join(home, STORE_FILE)
        try:
            info = os.stat(path)
            if os.stat(os.path.dirname(path)).st_mode & 0o022:
                return None
            if (info.st_mode & 0o170000) != 0o100000:
                return None
            if (info.st_mode & 0o777) not in (0o600, 0o400):
                return None
            if info.st_uid != os.getuid():
                return None
            with open(path, encoding="utf-8") as handle:
                return handle.read().strip() or None
        except OSError:
            return None

    def store_was_read():  # type: ignore[misc]
        return _FALLBACK_STORE["read"]

    def resolve_token_with_source(environ):  # type: ignore[misc]
        value = store_token()
        if value:
            return value, "store"
        value = (environ.get(TOKEN_ENV) or "").strip()
        if value:
            return value, "environment"
        return None, None

    def resolve_token(environ):  # type: ignore[misc]
        return resolve_token_with_source(environ)[0]


# ─────────────────────────────────────────────────────────────────────────────
# COMPILED-IN CONFIGURATION. Nothing below is read from the repository or the
# environment.
# ─────────────────────────────────────────────────────────────────────────────
API_HOST = "api.plexarm.com"
API_PATH = "/records/session-notice"
RECEIPT_PATH = "/records/session-notice/receipt"

#: This plugin's version, sent in the User-Agent so the API can tell which hook
#: asked. Equal to `.claude-plugin/plugin.json`'s `version`.
PLUGIN_VERSION = "1.25.0"
USER_AGENT = f"plexarm-plugin-hook/{PLUGIN_VERSION}"

# ─────────────────────────────────────────────────────────────────────────────
# THE SWITCHBOARD — is this hook on at all?
#
# `switches.json`, beside this file, carries the shipped default for every hook
# in the plugin. `PLEXARM_HOOKS_OFF` and `PLEXARM_HOOKS_ON` override it on one
# machine: comma-separated hook names, set for example in the `env` block of a
# user's `settings.json`. OFF beats ON beats the file beats default-on.
#
# This block is copied verbatim into every Python hook in this directory,
# because each hook runs as a standalone script. Keep the copies identical.
# ─────────────────────────────────────────────────────────────────────────────
HOOK_NAME = "session_start_due"
SWITCHES_FILE = "switches.json"
SWITCH_ON_ENV = "PLEXARM_HOOKS_ON"
SWITCH_OFF_ENV = "PLEXARM_HOOKS_OFF"


def switched_on(name: str, environ: dict) -> bool:
    """`False` only when the environment or the shipped file says so."""

    def _names(var: str) -> set:
        return {p.strip() for p in (environ.get(var) or "").split(",") if p.strip()}

    if name in _names(SWITCH_OFF_ENV):
        return False
    if name in _names(SWITCH_ON_ENV):
        return True
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, SWITCHES_FILE), encoding="utf-8") as handle:
            entry = json.load(handle)["hooks"][name]
        return bool(entry["on"])
    except (OSError, ValueError, KeyError, TypeError):
        return True


#: The connect timeout, set in the client; the overall bound is `DEADLINE_SECONDS`.
#: The `timeout` in `hooks.json` is only an outer bound above both.
CONNECT_TIMEOUT_SECONDS = 2.0

#: A socket timeout does not bound the name lookup, so the lookup runs on a
#: worker thread that is abandoned after this long.
RESOLVE_TIMEOUT_SECONDS = 2.0

#: Everything this hook does on the network, read and answer together, ends
#: this long after it started: a watchdog shuts the connection at the deadline.
DEADLINE_SECONDS = 7.0

#: With less than this left after the notice is printed, nothing more is sent;
#: the next new session is told again.
ANSWER_MIN_SECONDS_LEFT = 2.5

#: Only a new session asks; `resume`, `clear` and `compact` continue one that
#: already did.
ASK_ON_SOURCES = frozenset({"startup"})

MAX_ANSWER_BYTES = 64 * 1024

#: Printed on anything but a 200 whose body is a well-formed answer: a broken
#: connection, a timeout, a refusal, a body that is not the expected shape.
#: The same words Plexarm holds for this case; the hook keeps its own copy
#: because it runs standalone.
FAILURE_LINE = (
    "Plexarm could not count what is waiting on your person: this did not answer, and it "
    "does not mean nothing is waiting. plexarm_next will show it."
)

#: Printed instead when Plexarm ANSWERED, with a 401: the stored token was refused. "Did not
#: answer" would be untrue there, and `plexarm_next` would be refused too, so it names the way
#: back. The hook's own text: the server never prints it (`SESSION_STRINGS` holds the failure line).
REFUSED_LINE = (
    "Plexarm could not count what is waiting on your person: Plexarm did not accept the "
    "stored token, so this does not mean nothing is waiting. /plexarm:connect walks through "
    "the way back."
)

#: What `read_notice` returns for that 401, beside a notice tuple or None.
REFUSED = "refused"

#: Claude Code says whether anyone is attending the session. Absent means
#: attended: only a positive "nobody is here" is read as unattended.
ATTENDED_ENV = "CLAUDE_CODE_SESSION_ATTENDED"
ENTRYPOINT_ENV = "CLAUDE_CODE_ENTRYPOINT"


def _addresses(host: str, port: int) -> list:
    """`getaddrinfo` for `host`, or `[]` when it fails or outlasts
    `RESOLVE_TIMEOUT_SECONDS`. The worker thread is a daemon, so a lookup that
    never returns cannot keep the hook running."""
    found: list = []

    def lookup() -> None:
        try:
            found.extend(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except (OSError, UnicodeError):
            pass

    worker = threading.Thread(target=lookup, daemon=True)
    worker.start()
    worker.join(RESOLVE_TIMEOUT_SECONDS)
    return [] if worker.is_alive() else list(found)


def _open_socket(address: tuple, timeout: float, source_address=None) -> socket.socket:
    """`socket.create_connection`, with the name lookup bounded by `_addresses`."""
    addresses = _addresses(address[0], address[1])
    if not addresses:
        raise OSError("the API host did not resolve in time")
    error: OSError = OSError("no address could be reached")
    for family, kind, proto, _name, sockaddr in addresses:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            error = exc
            sock.close()
    raise error


def _connection() -> http.client.HTTPSConnection:
    """An HTTPS connection to `API_HOST` whose name lookup is bounded too.

    Only the TCP connect uses the looked-up address; the certificate is still
    verified against `API_HOST`.
    """
    connection = http.client.HTTPSConnection(API_HOST, timeout=CONNECT_TIMEOUT_SECONDS)
    connection._create_connection = _open_socket  # type: ignore[attr-defined]
    return connection


class _Clock:
    """Seconds left before `DEADLINE_SECONDS`, from the moment it was made."""

    def __init__(self) -> None:
        self._end = time.monotonic() + DEADLINE_SECONDS

    def left(self) -> float:
        return self._end - time.monotonic()


def attended(environ) -> bool:
    """`False` only when Claude Code positively says nobody is attending: the
    attended variable is "0", or the entry point is an SDK one."""
    if environ.get(ATTENDED_ENV) == "0":
        return False
    return not (environ.get(ENTRYPOINT_ENV) or "").startswith("sdk-")


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }


def _cut(connection) -> None:
    """The watchdog: end whatever the connection is doing, at the deadline."""
    sock = getattr(connection, "sock", None)
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def read_notice(connection, token: str, clock: _Clock):
    """Ask once. Returns `(notice, answer_token, reusable)`; `REFUSED` when
    Plexarm answered 401 (the stored token was not accepted); or None on any
    other failure: no answer, a timeout, a status other than 200 or 401, or a
    body that is not exactly the expected shape. **No retry.**

    `reusable` is whether the same connection can carry the answer back: the
    body was read to its end and the server did not say it will close."""
    try:
        connection.connect()
        # One connection only: never reopen it behind this hook's back.
        connection.auto_open = 0
        if clock.left() <= 0:
            return None
        if connection.sock is not None:
            connection.sock.settimeout(clock.left())
        connection.request("GET", API_PATH, headers=_headers(token))
        response = connection.getresponse()
        raw = response.read(MAX_ANSWER_BYTES + 1)
        if response.status == 401:
            return REFUSED
        if response.status != 200 or len(raw) > MAX_ANSWER_BYTES:
            return None
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict) or "notice" not in parsed or "receipt" not in parsed:
            return None
        notice, answer_token = parsed["notice"], parsed["receipt"]
        if notice is not None and (not isinstance(notice, str) or not notice.strip()):
            return None
        if answer_token is not None and (not isinstance(answer_token, str) or not answer_token):
            return None
        reusable = response.isclosed() and not response.will_close
        return notice, answer_token, reusable
    # Any failure at all is the failure line, never a silent exit: the person
    # must not read silence as "nothing is waiting".
    except Exception:  # noqa: BLE001
        return None


def send_answer(connection, token: str, answer_token: str, is_attended: bool, clock: _Clock) -> None:
    """Tell Plexarm the notice was printed, on the same connection. Its answer
    changes nothing here, and a failure is not retried: the next new session is
    told again."""
    try:
        if connection.sock is not None:
            connection.sock.settimeout(max(clock.left(), 0.001))
        body = json.dumps({"receipt": answer_token, "attended": is_attended}).encode("utf-8")
        headers = _headers(token)
        headers["Content-Type"] = "application/json"
        connection.request("POST", RECEIPT_PATH, body=body, headers=headers)
        connection.getresponse().read(MAX_ANSWER_BYTES)
    except Exception:  # noqa: BLE001 - the notice is already printed; nothing more to say
        return


def _emit(text: str) -> None:
    # A wrong `hookEventName` is not an error — the context is dropped silently.
    sys.stdout.write(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": text,
                }
            }
        )
        + "\n"
    )
    sys.stdout.flush()


def main() -> int:
    clock = _Clock()
    try:
        raw = sys.stdin.read()
    except (OSError, ValueError):
        raw = ""
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    if not switched_on(HOOK_NAME, os.environ):
        return 0
    if payload.get("source") not in ASK_ON_SOURCES:
        return 0

    token, source = resolve_token_with_source(os.environ)
    if not token or source != "store":
        return 0

    connection = _connection()
    watchdog = threading.Timer(max(clock.left(), 0.0), _cut, (connection,))
    watchdog.daemon = True
    watchdog.start()
    try:
        answer = read_notice(connection, token, clock)
        if answer is None:
            _emit(FAILURE_LINE)
            return 0
        if answer == REFUSED:
            _emit(REFUSED_LINE)
            return 0
        notice, answer_token, reusable = answer
        if notice is None:
            return 0
        # Plexarm's notice, word for word: built server-side from counts and
        # fixed wording. Nothing is computed here.
        _emit(notice)
        if answer_token is None or not reusable:
            return 0
        if clock.left() < ANSWER_MIN_SECONDS_LEFT:
            return 0
        send_answer(connection, token, answer_token, attended(os.environ), clock)
        return 0
    finally:
        watchdog.cancel()
        try:
            connection.close()
        except Exception:  # noqa: BLE001 - closing must never raise upward
            pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - a SessionStart hook must never fail loudly
        sys.exit(0)
