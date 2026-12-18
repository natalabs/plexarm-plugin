#!/bin/sh
""":"
exec /bin/sh "${0%/*}/python.sh" "$0" "$@"

Plexarm — the SessionStart due notice.

On a new session it asks Plexarm what is waiting on you and may add a short note. It can also tell Plexarm when you were told and whether Claude Code reports someone there, so later sessions can show what is new. Switching it off stops both.
Switch off: `PLEXARM_HOOKS_OFF=session_start_due`.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import threading
import time


# The credential, from `plexarm_credential.py`. The fallback makes the same calls; keep both the same.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from plexarm_credential import TOKEN_ENV, after_rejection, credential  # noqa: E402
except BaseException:  # noqa: BLE001 - a hook must not fail on its own imports
    import hashlib as _hashlib
    import subprocess as _subprocess

    TOKEN_ENV = "PLEXARM_TOKEN"

    def _fallback_access(extra: list, timeout: float) -> tuple:
        helpers = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "helpers")
        if os.name == "nt":
            command = [
                "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe",
                "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", os.path.join(helpers, "plexarm-headers.ps1"), "-TokenOnly",
            ]  # fmt: skip
            env = {"SystemRoot": "C:\\Windows"}
        else:
            command = ["/bin/sh", os.path.join(helpers, "plexarm-auth"), "access", *extra]
            env = {"PATH": "/usr/bin:/bin"}
        try:
            completed = _subprocess.run(  # noqa: S603 - absolute path, no shell
                command,
                capture_output=True,
                text=True,
                timeout=min(timeout, 8.0),
                env=env,
                stdin=_subprocess.DEVNULL,
                check=False,
            )
        except (OSError, _subprocess.SubprocessError, ValueError):
            return ("none", "unavailable")
        words = completed.stdout.strip().split()
        if completed.returncode != 0:
            return ("none", "unavailable")
        # Windows prints `token <t>`, `none absent` or `none unreadable`.
        kinds = ("token", "none") if os.name == "nt" else ("oauth", "token", "none")
        if len(words) == 2 and words[0] in kinds:
            return words[0], words[1]
        return ("none", "unavailable")

    def credential(timeout: float = 8.0, cached: bool = False) -> tuple:  # type: ignore[misc]
        return _fallback_access(["--cached"] if cached else [], timeout)

    def after_rejection(kind: str, value: str, timeout: float = 8.0):  # type: ignore[misc]
        if kind != "oauth" or os.name == "nt":
            return None
        digest = _hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
        fresh = _fallback_access(["--rejected", digest], timeout)
        return fresh if fresh[0] == "oauth" and fresh[1] != value else None


# Where the requests go. Fixed in the code.
API_HOST = "api.plexarm.com"
API_PATH = "/records/session-notice"
RECEIPT_PATH = "/records/session-notice/receipt"

#: Sent in the User-Agent. Keep equal to `.claude-plugin/plugin.json`'s `version`.
PLUGIN_VERSION = "1.26.2"
USER_AGENT = f"plexarm-plugin-hook/{PLUGIN_VERSION}"

# Is this hook on? `switches.json` holds the default, and PLEXARM_HOOKS_OFF or
# PLEXARM_HOOKS_ON overrides it (OFF wins). Keep this block identical in every hook.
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


#: Connect timeout, set in the client.
CONNECT_TIMEOUT_SECONDS = 2.0

#: Name lookup limit; the lookup runs on a worker thread.
RESOLVE_TIMEOUT_SECONDS = 2.0

#: A watchdog closes the connection this long after the hook started.
DEADLINE_SECONDS = 7.0

#: What the request keeps of the deadline while the credential call waits.
REQUEST_MIN_SECONDS = 2.0

#: With less than this left after the notice is printed, the receipt is not sent.
ANSWER_MIN_SECONDS_LEFT = 2.5

#: Only a new session asks.
ASK_ON_SOURCES = frozenset({"startup"})

MAX_ANSWER_BYTES = 64 * 1024

#: Printed when there is no well-formed answer.
FAILURE_LINE = (
    "Plexarm could not count what is waiting on your person: this did not answer, and it "
    "does not mean nothing is waiting. plexarm_next will show it."
)

#: Printed when Plexarm answered 401. On Windows the line does not name `/plexarm:connect`.
REFUSED_LINE = (
    "Plexarm could not count what is waiting on your person: Plexarm did not accept the "
    "stored token, so this does not mean nothing is waiting. Type /plexarm:connect to sign "
    "in, or store a new token."
)
REFUSED_LINE_WINDOWS = (
    "Plexarm could not count what is waiting on your person: Plexarm did not accept the "
    "stored token, so this does not mean nothing is waiting. The person can create a new "
    "token at plexarm.com/me/tokens and store it."
)

#: What `read_notice` returns for a 401.
REFUSED = "refused"

#: Claude Code says whether anyone is attending the session. Absent means attended.
ATTENDED_ENV = "CLAUDE_CODE_SESSION_ATTENDED"
ENTRYPOINT_ENV = "CLAUDE_CODE_ENTRYPOINT"


def _addresses(host: str, port: int) -> list:
    """`getaddrinfo` for `host`, or `[]` when it fails or takes longer than `RESOLVE_TIMEOUT_SECONDS`."""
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
    """An HTTPS connection to `API_HOST` with a bounded name lookup."""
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
    """`False` only when the attended variable is "0" or the entry point is an SDK one."""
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
    """The watchdog: shut the connection at the deadline."""
    sock = getattr(connection, "sock", None)
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def read_notice(connection, token: str, clock: _Clock):
    """Ask once. Returns `(notice, answer_token, reusable)`, `REFUSED` on a 401, or None on any
    other failure. No retry. `reusable`: whether the same connection can carry the receipt."""
    try:
        connection.connect()
        # One connection only.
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
    # Any failure prints the failure line.
    except Exception:  # noqa: BLE001
        return None


def send_answer(connection, token: str, answer_token: str, is_attended: bool, clock: _Clock) -> None:
    """Tell Plexarm the notice was printed, on the same connection. One attempt, not retried."""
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

    # Leaves the request at least `REQUEST_MIN_SECONDS` of the deadline.
    kind, token = credential(max(0.0, clock.left() - REQUEST_MIN_SECONDS))
    if kind not in ("oauth", "token"):
        # Nothing to send.
        return 0

    # The watchdog cuts whichever connection is current at the deadline.
    current = [_connection()]
    watchdog = threading.Timer(max(clock.left(), 0.0), lambda: _cut(current[0]))
    watchdog.daemon = True
    watchdog.start()
    try:
        connection = current[0]
        answer = read_notice(connection, token, clock)
        if answer == REFUSED and kind == "oauth":
            # One retry with a fresh key; silent if there is none.
            fresh = after_rejection(kind, token, max(0.0, clock.left() - REQUEST_MIN_SECONDS))
            if fresh is None:
                return 0
            kind, token = fresh
            try:
                connection.close()
            except Exception:  # noqa: BLE001 - closing must never raise upward
                pass
            current[0] = connection = _connection()
            answer = read_notice(connection, token, clock)
        if answer is None:
            _emit(FAILURE_LINE)
            return 0
        if answer == REFUSED:
            if kind != "token":
                return 0
            _emit(REFUSED_LINE_WINDOWS if os.name == "nt" else REFUSED_LINE)
            return 0
        notice, answer_token, reusable = answer
        if notice is None:
            return 0
        # Plexarm's notice, printed as received.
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
            current[0].close()
        except Exception:  # noqa: BLE001 - closing must never raise upward
            pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - a SessionStart hook must never fail loudly
        sys.exit(0)
