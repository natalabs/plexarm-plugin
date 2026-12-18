"""Plexarm — the hooks' credential client, shared by every hook.

The hooks ask the plugin's auth program, `helpers/plexarm-auth`, for the credential:

    /bin/sh <plugin>/helpers/plexarm-auth access
        -> `oauth <key>`, `token <token>`, or `none <ended|absent|unreadable|unavailable>`

`credential()` returns that as `(kind, value)`. After a 401 to a sign-in key, `after_rejection`
asks once more with `access --rejected <first 16 hex of sha256(key)>` and the hook retries once.
A token is not retried. On Windows the token file is read through `helpers/plexarm-headers.ps1
-TokenOnly`, which answers `token <token>`, `none absent` or `none unreadable`.
The credential check reads `PLEXARM_TOKEN` only to say the plugin does not use it.
Each hook keeps a fallback copy of the same call. Keep every copy the same.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time

#: Read only to say the plugin does not use it.
TOKEN_ENV = "PLEXARM_TOKEN"

#: The auth program, in the plugin's `helpers` folder.
AUTH_PROGRAM = "plexarm-auth"

#: Timeout for `plexarm-auth access`.
ACCESS_TIMEOUT_SECONDS = 8.0

#: Timeout for `plexarm-auth status`, which reads the store and makes no network call.
STATUS_TIMEOUT_SECONDS = 3.0

#: Timeout for PowerShell, which can be slow to start.
WINDOWS_TIMEOUT_SECONDS = 8.0

#: What `access` may answer after `none`.
NONE_REASONS = frozenset({"ended", "absent", "unreadable", "unavailable"})

#: A credential is one printable word.
_VALUE = re.compile(r"^[A-Za-z0-9_.~:/+=-]{1,1024}$")

#: An account or person alias, as `GET /records/identity` returns it.
_ALIAS = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")

UNAVAILABLE = ("none", "unavailable")


def _auth_path() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "helpers", AUTH_PROGRAM)


def _child_env() -> dict:
    """The environment `plexarm-auth` starts in, built here and not inherited.
    The session bus address is built from the user id."""
    getuid = getattr(os, "getuid", None)
    env = {"PATH": "/usr/bin:/bin"}
    if getuid is not None:
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path=/run/user/{getuid()}/bus"
    return env


def rejected_hash(value: str) -> str:
    """The first 16 hex of sha256(value), as `--rejected` takes it."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def parse_access(text: str) -> tuple[str, str]:
    """`access`'s first line as `(kind, value)`; anything unexpected is
    `("none", "unavailable")`."""
    parts = (text or "").strip().splitlines()[:1]
    words = parts[0].split() if parts else []
    if len(words) != 2:
        return UNAVAILABLE
    kind, value = words
    if kind == "none":
        return ("none", value) if value in NONE_REASONS else UNAVAILABLE
    if kind in ("oauth", "token") and _VALUE.match(value):
        return kind, value
    return UNAVAILABLE


def _windows_token(timeout: float) -> tuple[str, str]:
    """The token file on Windows through `plexarm-headers.ps1 -TokenOnly`.
    Only the helper's own `none absent` means no token; anything else that fails is "unavailable"."""
    helper = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "helpers", "plexarm-headers.ps1"
    )
    command = [
        "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe",
        "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
        "-File", helper, "-TokenOnly",
    ]  # fmt: skip
    try:
        completed = subprocess.run(  # noqa: S603 - absolute path, no shell, fixed argv
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={"SystemRoot": "C:\\Windows"},
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return UNAVAILABLE
    if completed.returncode != 0:
        return UNAVAILABLE
    answer = parse_access(completed.stdout)
    return UNAVAILABLE if answer[0] == "oauth" else answer


def _ask(command: list, timeout: float) -> str | None:
    """Run one `plexarm-auth` command and return its stdout, or None."""
    try:
        completed = subprocess.run(  # noqa: S603 - absolute path, no shell, fixed argv
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_child_env(),
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    # Exit 0 is the only answer.
    return completed.stdout if completed.returncode == 0 else None


def credential(timeout: float = ACCESS_TIMEOUT_SECONDS, cached: bool = False) -> tuple[str, str]:
    """`(kind, value)`: `("oauth", key)`, `("token", token)` or `("none", reason)`.
    `cached=True` (`access --cached`) asks for the cached key only and does not renew."""
    if timeout <= 0:
        return UNAVAILABLE
    if os.name == "nt":
        return _windows_token(timeout)
    if cached:
        command = ["/bin/sh", _auth_path(), "access", "--cached"]
    else:
        command = ["/bin/sh", _auth_path(), "access"]
    return parse_access(_ask(command, timeout) or "")


def after_rejection(kind: str, value: str, timeout: float = ACCESS_TIMEOUT_SECONDS) -> tuple[str, str] | None:
    """The credential to retry with once after a 401 to `value`, or None.
    Only a sign-in key is retried, and only with a different key."""
    if kind != "oauth" or os.name == "nt" or timeout <= 0:
        return None
    command = ["/bin/sh", _auth_path(), "access", "--rejected", rejected_hash(value)]
    fresh = parse_access(_ask(command, timeout) or "")
    if fresh[0] != "oauth" or fresh[1] == value:
        return None
    return fresh


def status(timeout: float = STATUS_TIMEOUT_SECONDS) -> tuple[str, int | None, bool]:
    """`(state, connected epoch or None, a token is also stored)` from `plexarm-auth status`
    and `plexarm-auth has-token`; neither makes a network call. `state` is `live`, `ended`,
    `token`, `absent`, `unreadable` or `unavailable`. POSIX only."""
    if timeout <= 0:
        return "unavailable", None, False
    started = time.monotonic()
    command = ["/bin/sh", _auth_path(), "status"]
    words = ((_ask(command, timeout) or "").strip().splitlines()[:1] or [""])[0].split()
    if not words:
        return "unavailable", None, False
    state = words[0]
    if state in ("live", "ended"):
        connected = None
        if state == "live" and len(words) == 2 and words[1].isdigit():
            connected = int(words[1])
        # Both reads share `timeout`.
        left = timeout - (time.monotonic() - started)
        return state, connected, has_token(left) if left > 0 else False
    if state in ("token", "absent", "unreadable") and len(words) == 1:
        return state, None, state == "token"
    return "unavailable", None, False


def has_token(timeout: float = STATUS_TIMEOUT_SECONDS) -> bool:
    """Whether a token is stored beside the sign-in (`plexarm-auth has-token`)."""
    if timeout <= 0:
        return False
    command = ["/bin/sh", _auth_path(), "has-token"]
    return (_ask(command, timeout) or "").strip() == "yes"


def whoami(timeout: float = ACCESS_TIMEOUT_SECONDS) -> tuple[str, str] | tuple[str, str, str]:
    """`("me", account, person)` for the stored sign-in, validated (and renewed
    when its key was refused), or `("none", reason)`. POSIX only."""
    if timeout <= 0:
        return UNAVAILABLE
    command = ["/bin/sh", _auth_path(), "whoami"]
    words = ((_ask(command, timeout) or "").strip().splitlines()[:1] or [""])[0].split()
    if len(words) == 2 and words[0] == "none":
        # `rejected`: Plexarm refused the key.
        return ("none", words[1] if words[1] in NONE_REASONS | {"rejected"} else "unavailable")
    if len(words) == 2 and all(_ALIAS.match(w) for w in words):
        return ("me", words[0], words[1])
    return UNAVAILABLE
