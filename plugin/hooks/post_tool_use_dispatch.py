#!/bin/sh
""":"
exec /bin/sh "${0%/*}/python.sh" "$0" "$@"

Plexarm — the dispatch capture hook.

Runs in the background after Claude Code's `Agent` tool call. Off until you switch on Subagent
recording (Settings › Preferences on plexarm.com, once an owner or admin allows it for the
account). It first asks the Plexarm API whether you have, with no body:

    GET https://api.plexarm.com/records/dispatch/consent
    Authorization: Bearer <your token>

Only on the answer `{"on": true}` does it send which agent started which:

    POST https://api.plexarm.com/records/dispatch
    Authorization: Bearer <your token>
    {"call_id": ..., "dispatcher": ..., "dispatched": ...}

Those are the tool call's id, the type of the agent that made the call (`null` on the main
session), and the type of the agent started. It sends no prompt, description, output, session id
or path, and prints nothing. The token comes from the plugin's credential store.
Switch off: `PLEXARM_HOOKS_OFF=post_tool_use_dispatch`, or in `switches.json`.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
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


# The retry policy, from `plexarm_retry.py`. The fallback sends once and does not retry.
try:
    from plexarm_retry import (  # noqa: E402
        ATTEMPT_HEADER,
        HOOK_MAX_ATTEMPTS,
        retry_after_seconds,
        with_retry,
    )
except BaseException:  # noqa: BLE001 - a hook must not fail on its own imports
    ATTEMPT_HEADER = "X-Plexarm-Attempt"
    HOOK_MAX_ATTEMPTS = 1

    def retry_after_seconds(value):  # type: ignore[misc]
        return None

    def with_retry(attempt_once, **_ignored):  # type: ignore[misc]
        return attempt_once(1)[0], 1


API_HOST = "api.plexarm.com"
API_PATH = "/records/dispatch"
CONSENT_PATH = "/records/dispatch/consent"


# Is this hook on? `switches.json` holds the default, and PLEXARM_HOOKS_OFF or
# PLEXARM_HOOKS_ON overrides it (OFF wins). Keep this block identical in every hook.
HOOK_NAME = "post_tool_use_dispatch"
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


#: Connect and read timeouts, set in the client.
CONNECT_TIMEOUT_SECONDS = 2.0
READ_TIMEOUT_SECONDS = 5.0

#: Name lookup limit; the lookup runs on a worker thread.
RESOLVE_TIMEOUT_SECONDS = 2.0

#: The tool names a dispatch arrives under.
DISPATCH_TOOLS = frozenset({"Agent", "Task"})

#: A value outside these bounds is not sent.
_CALL_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
#: Identifier characters only (a plugin agent's type carries a `:`). Anything else is not sent.
_AGENT_TYPE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")

#: A busy answer follows the shared policy in `plexarm_retry.py`, up to `HOOK_MAX_ATTEMPTS`.
#: Nothing else is retried, and the consent question is not.


def _agent_type(value: object) -> str | None:
    if isinstance(value, str) and _AGENT_TYPE.fullmatch(value):
        return value
    return None


def body_from(payload: object) -> dict | None:
    """The request body, or None when this call is not a dispatch to send.
    Reads `tool_name`, `tool_use_id`, `agent_type` and `tool_input.subagent_type`, and copies three."""
    if not isinstance(payload, dict) or payload.get("tool_name") not in DISPATCH_TOOLS:
        return None
    call_id = payload.get("tool_use_id")
    if not isinstance(call_id, str) or not _CALL_ID.fullmatch(call_id):
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    dispatched = _agent_type(tool_input.get("subagent_type"))
    if dispatched is None:
        # No type, nothing sent.
        return None
    if "agent_type" in payload and payload["agent_type"] is not None:
        dispatcher = _agent_type(payload["agent_type"])
        if dispatcher is None:
            return None
    else:
        dispatcher = None
    return {"call_id": call_id, "dispatcher": dispatcher, "dispatched": dispatched}


class Held:
    """The credential this run sends. It uses the cached key (`access --cached`) and does not renew the sign-in."""

    def __init__(self, kind: str, value: str):
        self.kind = kind
        self.value = value


#: When this run started.
_STARTED = time.monotonic()


def remaining() -> float:
    """Seconds left for a credential call inside this run's own budget."""
    return max(0.0, min(8.0, WALL_CLOCK_SECONDS - 1.0 - (time.monotonic() - _STARTED)))


def _held(credential_or_token) -> Held:
    """A bare token string is treated as a token."""
    return credential_or_token if isinstance(credential_or_token, Held) else Held("token", credential_or_token)


def consented(held: Held) -> bool:
    """`GET /records/dispatch/consent`, asked once. True only for a 200 whose body is a
    JSON object with `"on": true`; anything else is off."""
    held = _held(held)
    status, raw = exchange("GET", CONSENT_PATH, held.value, None)
    if status != 200:
        return False
    try:
        answer = json.loads(raw)
    except ValueError:
        return False
    return type(answer) is dict and answer.get("on") is True


def send(held: Held, body: dict) -> int:
    """`POST /records/dispatch`, retrying a busy answer by the shared policy.
    The same body and call id on every attempt. Returns the last status."""
    held = _held(held)
    status, _attempts = with_retry(
        lambda attempt: post(held.value, body, attempt),
        max_attempts=HOOK_MAX_ATTEMPTS,
        sleep=time.sleep,
    )
    return status


def post(token: str, body: dict, attempt: int = 1) -> tuple[int, float | None]:
    """One attempt, numbered from 1. Returns the status (0 for no answer) and
    the answer's `Retry-After` in seconds, or None."""
    status, _raw, retry_after = request("POST", API_PATH, token, body, attempt)
    return status, retry_after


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


def connection() -> http.client.HTTPConnection:
    return _connection()


def exchange(method: str, path: str, token: str, body: dict | None) -> tuple[int, bytes]:
    """One request. Returns the status and at most 4096 bytes of the answer;
    `(0, b"")` for no answer."""
    status, raw, _retry_after = request(method, path, token, body)
    return status, raw


def request(
    method: str, path: str, token: str, body: dict | None, attempt: int | None = None
) -> tuple[int, bytes, float | None]:
    """`exchange`, plus the answer's `Retry-After` in seconds (None when absent).
    A numbered attempt sends its number in `X-Plexarm-Attempt`."""
    conn = connection()
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "plexarm-plugin-hook",
    }
    if attempt is not None:
        headers[ATTEMPT_HEADER] = str(int(attempt))
    encoded = None
    if body is not None:
        encoded = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    try:
        conn.connect()
        if conn.sock is not None:
            conn.sock.settimeout(READ_TIMEOUT_SECONDS)
        conn.request(method, path, body=encoded, headers=headers)
        response = conn.getresponse()
        retry_after = retry_after_seconds(response.getheader("Retry-After"))
        return response.status, response.read(4096), retry_after
    except (OSError, socket.timeout, http.client.HTTPException):
        return 0, b"", None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - closing must never raise upward
            pass


#: Bounds the whole run, where the platform allows it.
WALL_CLOCK_SECONDS = 20


def main() -> int:
    timed = hasattr(signal, "SIGALRM")
    if timed:
        signal.signal(signal.SIGALRM, lambda signum, frame: os._exit(0))
        signal.alarm(WALL_CLOCK_SECONDS)
    try:
        return run()
    finally:
        if timed:
            signal.alarm(0)


def run() -> int:
    # Order: switch, credential, consent question, and only then stdin.
    if not switched_on(HOOK_NAME, os.environ):
        return 0
    held = Held(*credential(remaining(), cached=True))
    if held.kind not in ("oauth", "token"):
        return 0
    if not consented(held):
        return 0
    try:
        payload = json.loads(sys.stdin.read() or "null")
    except (OSError, ValueError):
        return 0
    body = body_from(payload)
    del payload
    if body is None:
        return 0
    send(held, body)
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - a capture hook must never fail loudly
        sys.exit(0)
