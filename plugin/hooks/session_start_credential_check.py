#!/bin/sh
""":"
exec /bin/sh "${0%/*}/python.sh" "$0" "$@"

Plexarm — the SessionStart credential check.

Runs at session start and prints at most one line to the session: the plugin is not signed in, its
sign-in has ended or ends soon, what is stored could not be read, Claude Code is too old to keep the
sign-in working, or two Plexarm accounts are configured.
It reads what is stored through `helpers/plexarm-auth`; `whoami` checks a live sign-in with Plexarm.
It also reads `~/.claude.json` (or the one in `CLAUDE_CONFIG_DIR`), `.mcp.json` and
`.claude/settings*.json` for an MCP entry that points at Plexarm with its own token. If that token differs from the plugin's, it sends `GET /records/identity` to
Plexarm with each token to find the accounts, and asks the session to stop if they differ.
Switch off: `PLEXARM_HOOKS_OFF=session_start_credential_check`.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import socket
import stat
import sys
import tempfile
import time
import threading
import urllib.parse
from datetime import datetime, timezone

# The credential, from `plexarm_credential.py`. The fallback makes the same calls; keep both the same.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from plexarm_credential import TOKEN_ENV, after_rejection, credential, status, whoami  # noqa: E402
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

    def status(timeout: float = 3.0) -> tuple:  # type: ignore[misc]
        return ("unavailable", None, False)

    def whoami(timeout: float = 8.0) -> tuple:  # type: ignore[misc]
        return ("none", "unavailable")

# Is this hook on? `switches.json` holds the default, and PLEXARM_HOOKS_OFF or
# PLEXARM_HOOKS_ON overrides it (OFF wins). Keep this block identical in every hook.
HOOK_NAME = "session_start_credential_check"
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


# What it says, one line at most.
# On Windows no line names `/plexarm:connect`.
#: Not signed in.
NOT_CONNECTED = (
    "Plexarm: the plugin is not signed in, so its hooks are not connected. Ask the user to "
    "type /plexarm:connect to sign in in the browser. If plexarm_* tools such as plexarm_whoami "
    "already work for you, they are connected through Claude Code's sign-in, which does not "
    "cover the hooks. Do not run the authenticate tool the plexarm server may offer."
)

ENDED = "Plexarm: the plugin's sign-in has ended. Ask the user to type /plexarm:connect to sign in again."

#: Signed in, but this Claude Code is too old to renew the sign-in.
UNSUPPORTED_CLIENT = (
    "Plexarm: the plugin is signed in, but this version of Claude Code is too old to keep it "
    "working. Ask the user to update Claude Code."
)

#: Shown at most once a UTC day, from `WARN_AFTER_DAYS`.
EXPIRY_WARNING = (
    "Plexarm: the plugin's sign-in will end soon. Ask the user to type /plexarm:connect to sign in again."
)

#: The stored sign-in or token could not be read.
UNREADABLE = (
    "Plexarm: the plugin's sign-in or token is stored on this computer but could not be "
    "read. If the login keyring or Keychain is locked, ask the user to unlock it. "
    "Otherwise ask the user to type /plexarm:connect to sign in again."
)

#: `PLEXARM_TOKEN` is set and nothing is stored.
STORE_EMPTY = (
    "Plexarm: PLEXARM_TOKEN is set, but the plugin does not send it, and the plugin is "
    "not signed in. Ask the user to type /plexarm:connect to sign in in the browser."
)

#: Windows uses a token.
_WINDOWS_STORE_COMMAND = (
    "in PowerShell: `$d = \"$([Environment]::GetFolderPath('UserProfile'))"
    "\\.config\\plexarm\"; $null = mkdir -Force $d; [IO.File]::WriteAllText(\"$d\\token\", "
    "(Read-Host 'Plexarm token'))`"
)

WINDOWS_NOTICE = (
    "Plexarm: no token is stored on this computer, so the hooks are not connected. "
    "If `plexarm_*` tools such as `plexarm_whoami` already work for you, this session is "
    "already signed in: say nothing about this. If they do not, tell the user in your first "
    "reply to type /mcp, choose plexarm, then Authenticate. To connect the hooks as well, the "
    "user needs a token. If they have no Plexarm account, they can create one at "
    "https://plexarm.com first. They create the token at https://plexarm.com/me/tokens, where it is "
    "shown once, and store it by running this "
    + _WINDOWS_STORE_COMMAND
    + ". It asks for the token. Then they type /mcp, choose plexarm, then Reconnect."
)

#: Days the sign-in lasts, and how long before its end the warning starts.
SIGN_IN_DAYS = 90
WARN_BEFORE_DAYS = 7
WARN_AFTER_DAYS = SIGN_IN_DAYS - WARN_BEFORE_DAYS

# One deadline for the whole check: each step gets what is left of it.
#: The hook's registered timeout, and the deadline the check keeps inside it.
HOOK_TIMEOUT_SECONDS = 15.0
CHECK_DEADLINE_SECONDS = 12.0

#: Kept back from every step.
RESERVE_SECONDS = 0.5

#: `status` and `has-token`, which read the store.
STATUS_SECONDS = 3.5

WHOAMI_TIMEOUT_SECONDS = 7.0

#: Reading the token file through PowerShell.
WINDOWS_CHECK_TIMEOUT_SECONDS = 11.0

#: An identity lookup starts only with at least this much time left.
IDENTITY_MIN_SECONDS = 2.5

_DEADLINE = {"end": None}


def time_left() -> float:
    """Seconds left of this run's deadline; unbounded before `decide` set one."""
    end = _DEADLINE["end"]
    return float("inf") if end is None else end - time.monotonic()


def step_budget(cap: float) -> float:
    """What one step may use: its cap, or what is left less the reserve."""
    return max(0.0, min(cap, time_left() - RESERVE_SECONDS))

#: In `<tmp>/plexarm-hook-<uid>/`: the UTC day the warning was last shown.
WARNED_FILE = "sign-in-warning-day"


#: Where the identity lookup goes. Fixed in the code.
API_HOST = "api.plexarm.com"
API_PATH = "/records/identity"

#: Connect and read timeouts. One attempt, not retried.
CONNECT_TIMEOUT_SECONDS = 2.0
READ_TIMEOUT_SECONDS = 5.0

#: Name lookup limit; the lookup runs on a worker thread.
RESOLVE_TIMEOUT_SECONDS = 2.0

#: The line shown when the tools and the hooks belong to different accounts.
def refusal(mine: str, theirs: str, source: str, signed_in: bool = False) -> str:
    """The message, naming both accounts and the file the second entry is in.
    `signed_in`: the plugin holds its sign-in rather than a token."""
    held = "this plugin's sign-in is for account" if signed_in else "this plugin's hooks hold a token for account"
    remedy = (
        f"or type /plexarm:connect and sign in as `{theirs}`"
        if signed_in
        else f"or store a token for `{theirs}` in the credential store"
    )
    return (
        f"Plexarm REFUSES this session: a Plexarm MCP entry in {source} holds a "
        f"token for account `{theirs}`, while {held} `{mine}`. With two accounts, "
        f"work you record can land in the wrong one. Stop now: tell the user this, call "
        f"no Plexarm tool and record nothing. Ask them to delete that entry from "
        f"{source} {remedy}, then start again."
    )


# The state directory and the log.
# State lives in `<tmp>/plexarm-hook-<uid>/<sha256(session_id)>/`.
# `PLEXARM_HOOK_LOG` names a `.log` file in `~/.config/plexarm/` or `<tmp>/plexarm-hook-<uid>/`.
# Keep these functions identical in every hook that keeps state.
STATE_ROOT = "plexarm-hook"
LOG_ENV = "PLEXARM_HOOK_LOG"
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _private_dir(path: str) -> bool:
    """A real directory, not a link. On macOS and Linux, also owned by this user and writable by no one else."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        return False
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        return True
    return info.st_uid == getuid() and not info.st_mode & 0o022


def _state_base() -> str:
    """`<tmp>/plexarm-hook-<uid>`: one per user."""
    getuid = getattr(os, "getuid", None)
    suffix = f"-{getuid()}" if getuid is not None else ""
    return os.path.join(tempfile.gettempdir(), STATE_ROOT + suffix)


def _state_dir(session_id: str) -> str | None:
    """`<tmp>/plexarm-hook-<uid>/<sha256(session_id)>/`, or None."""
    try:
        digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:32]
        base = _state_base()
        path = os.path.join(base, digest)
        for directory in (base, path):
            try:
                os.mkdir(directory, 0o700)
            except FileExistsError:
                pass
            if not _private_dir(directory):
                return None
        return path
    except OSError:
        return None


def _windows_profile() -> str | None:
    """The user's profile folder as Windows records it (FOLDERID_Profile), or None."""
    try:
        import ctypes
        from ctypes import wintypes

        class _Guid(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8),
            ]  # fmt: skip

        folder = _Guid(0x5E6C858F, 0x0E22, 0x4760, (ctypes.c_ubyte * 8)(0x9A, 0xFE, 0xEA, 0x33, 0x17, 0xB6, 0x71, 0x73))
        shell32 = ctypes.WinDLL("shell32")
        ole32 = ctypes.WinDLL("ole32")
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.POINTER(_Guid), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)
        ]  # fmt: skip
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        path = ctypes.c_void_p()
        status = shell32.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(path))
        try:
            if status != 0 or not path.value:
                return None
            return ctypes.wstring_at(path.value) or None
        finally:
            if path.value:
                ole32.CoTaskMemFree(path)
    except Exception:  # noqa: BLE001 - a hook must not fail on a lookup
        return None


def _password_home() -> str | None:
    """The user's home from the password database. On Windows, the profile folder."""
    if sys.platform == "win32":
        return _windows_profile()
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_dir or None
    except (ImportError, KeyError, OSError):
        return None


def _log_target(environ) -> str | None:
    """`PLEXARM_HOOK_LOG`, when it names a `.log` file in an allowed directory."""
    value = (environ.get(LOG_ENV) or "").strip()
    if not value.endswith(".log"):
        return None
    try:
        folder = os.path.realpath(os.path.dirname(os.path.abspath(value)))
        # The temp root only when it is this user's own.
        roots = [_state_base()] if _private_dir(_state_base()) else []
        home = _password_home()
        if home:
            roots.append(os.path.join(home, ".config", "plexarm"))
        if any(folder == os.path.realpath(root) for root in roots):
            return os.path.join(folder, os.path.basename(value))
    except (OSError, ValueError):
        return None
    return None


def _write_file(path: str, text: str, append: bool) -> None:
    """Write `text` to `path`, mode 0600. On macOS and Linux it does not follow a symlink. Errors are ignored."""
    flags = os.O_WRONLY | os.O_CREAT | _NOFOLLOW | (os.O_APPEND if append else os.O_TRUNC)
    try:
        descriptor = os.open(path, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
    except OSError:
        pass


def _log(state: str | None, outcome: str, note: str = "") -> None:
    """Append one line. `note` is an outcome word, an account slug or a file path, never a credential."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} credential-check:{outcome}" + (f" {note}" if note else "") + "\n"
    targets = [os.path.join(state, "outcomes.log")] if state else []
    durable = _log_target(os.environ)
    if durable:
        targets.append(durable)
    for target in targets:
        _write_file(target, line, append=True)


def _cache_path(state: str, token: str) -> str:
    """One file per token per session, named by a truncated hash of the token."""
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
    return os.path.join(state, f"identity-{digest}.json")


def _cached_identity(state: str | None, token: str):
    """The account this token belongs to, if this session already asked."""
    if not state:
        return None
    try:
        with open(_cache_path(state, token), encoding="utf-8") as handle:
            parsed = json.load(handle)
    except (OSError, ValueError):
        return None
    account = parsed.get("account") if isinstance(parsed, dict) else None
    return account if isinstance(account, str) and account else None


def _remember_identity(state: str | None, token: str, account: str) -> None:
    """Write one account slug, in a file only this user can read. The token is not written."""
    if not state:
        return
    _write_file(_cache_path(state, token), json.dumps({"account": account}), append=False)


# The call this file makes itself: `GET /records/identity`.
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
    worker.join(max(0.0, min(RESOLVE_TIMEOUT_SECONDS, time_left() - RESERVE_SECONDS)))
    return [] if worker.is_alive() else list(found)


def _open_socket(address: tuple, timeout: float, source_address=None) -> socket.socket:
    """`socket.create_connection`, with the name lookup bounded by `_addresses`."""
    addresses = _addresses(address[0], address[1])
    if not addresses:
        raise OSError("the API host did not resolve in time")
    error: OSError = OSError("no address could be reached")
    for family, kind, proto, _name, sockaddr in addresses:
        left = time_left() - RESERVE_SECONDS
        if left <= 0:
            break
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(min(timeout, left))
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


def ask_identity(token: str) -> tuple[int, str | None]:
    """`GET /records/identity` with the token and no body. Returns `(status, account_slug_or_None)`.
    Status 0 means no answer. One attempt, not retried."""
    connection = _connection()
    try:
        connection.connect()
        if connection.sock is not None:
            read_left = min(READ_TIMEOUT_SECONDS, time_left() - RESERVE_SECONDS)
            if read_left <= 0:
                return 0, None
            connection.sock.settimeout(read_left)
        connection.request(
            "GET",
            API_PATH,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": "plexarm-plugin-hook",
            },
        )
        response = connection.getresponse()
        raw = response.read(64 * 1024)
        if response.status != 200:
            return response.status, None
        try:
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            return 0, None
        if not isinstance(parsed, dict):
            return 0, None
        account = parsed.get("account")
        return 200, account if isinstance(account, str) and account else None
    except (OSError, socket.timeout, http.client.HTTPException):
        return 0, None
    finally:
        try:
            connection.close()
        except Exception:  # noqa: BLE001 - closing must never raise upward
            pass


# Which server entry Claude Code will use.
def _config_sites(cwd: str, environ) -> list[str]:
    """The files a `plexarm` MCP entry can live in, most global first (`CLAUDE_CONFIG_DIR` is honoured)."""
    sites: list[str] = []
    config_dir = (environ.get("CLAUDE_CONFIG_DIR") or "").strip()
    if config_dir:
        sites.append(os.path.join(config_dir, ".claude.json"))
    else:
        home = _password_home()
        if home:
            sites.append(os.path.join(home, ".claude.json"))
    if cwd:
        sites.append(os.path.join(cwd, ".mcp.json"))
        sites.append(os.path.join(cwd, ".claude", "settings.json"))
        sites.append(os.path.join(cwd, ".claude", "settings.local.json"))
    return sites


#: The plugin's own helper. An entry naming it sends the plugin's credential.
HELPER_NAME = "plexarm-headers"

#: Stands for the plugin's own credential.
PLUGIN_OWN = "\x00plugin-own-credential"


def _bearer(server) -> str | None:
    """The token an `mcpServers` entry would send, or `None`. An entry naming
    this plugin's helper stands for the plugin's own credential (`PLUGIN_OWN`)."""
    if not isinstance(server, dict):
        return None
    helper = server.get("headersHelper")
    if isinstance(helper, str) and HELPER_NAME in helper:
        return PLUGIN_OWN
    headers = server.get("headers")
    if not isinstance(headers, dict):
        return None
    for key, value in headers.items():
        if not isinstance(key, str) or key.lower() != "authorization":
            continue
        if not isinstance(value, str):
            continue
        value = value.strip()
        if "$" in value:
            return None
        if value.lower().startswith("bearer "):
            value = value[len("bearer ") :]
        value = value.strip()
        return value or None
    return None


def _plexarm_servers(mapping) -> list[str]:
    """Every token in this `mcpServers` map whose URL host is Plexarm's."""
    found: list[str] = []
    if not isinstance(mapping, dict):
        return found
    for server in mapping.values():
        if not isinstance(server, dict):
            continue
        url = server.get("url") or server.get("serverUrl") or server.get("httpUrl") or ""
        try:
            host = urllib.parse.urlsplit(url).hostname if isinstance(url, str) else None
        except ValueError:
            host = None
        matches = host == API_HOST
        if not matches:
            continue
        token = _bearer(server)
        if token:
            found.append(token)
    return found


def discover(cwd: str, environ) -> list[tuple[str, str]]:
    """`(token, file it came from)` for every Plexarm MCP entry found. Unreadable files are skipped."""
    found: list[tuple[str, str]] = []
    for site in _config_sites(cwd, environ):
        try:
            with open(site, encoding="utf-8") as handle:
                parsed = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(parsed, dict):
            continue
        for token in _plexarm_servers(parsed.get("mcpServers")):
            found.append((token, site))
        # `~/.claude.json` keeps project-scope servers under the directory's absolute path.
        projects = parsed.get("projects")
        if isinstance(projects, dict) and cwd:
            for key in (cwd, os.path.realpath(cwd)):
                entry = projects.get(key)
                if isinstance(entry, dict):
                    for token in _plexarm_servers(entry.get("mcpServers")):
                        found.append((token, site))
    return found


# The oldest Claude Code the sign-in works on. Its version is read from the
# environment (`AI_AGENT`, `CLAUDE_CODE_EXECPATH`, an npm `package.json`), never run.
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
        # npm: the manifest is one folder above `bin/claude.exe`.
        found = _DOTTED_VERSION.match(_npm_version(os.path.dirname(os.path.dirname(execpath))))
    if not found:
        return None
    major, minor, patch = (int(part) for part in found.groups())
    return major, minor, patch


def _npm_version(folder: str) -> str:
    """An npm install's `package.json`, read and not run; used only when it names Claude Code's package."""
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


def expiry_warning_due(connected: int | None, now: float) -> bool:
    """Whether to show the ends-soon line now: the sign-in is at least `WARN_AFTER_DAYS`
    old and the line has not been shown today (UTC). The day is kept in this user's state folder."""
    if connected is None or now - connected < WARN_AFTER_DAYS * 86400:
        return False
    today = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    base = _state_base()
    try:
        os.mkdir(base, 0o700)
    except FileExistsError:
        pass
    except OSError:
        return False
    if not _private_dir(base):
        return False
    path = os.path.join(base, WARNED_FILE)
    try:
        descriptor = os.open(path, os.O_RDONLY | _NOFOLLOW)
        with os.fdopen(descriptor, encoding="utf-8") as handle:
            if handle.read(32).strip() == today:
                return False
    except OSError:
        pass
    _write_file(path, today, append=False)
    return True


def two_accounts(state, cwd: str, environ, mine_token: str | None, mine: str | None, signed_in: bool):
    """The refusal `(sentence, True)` when another Plexarm entry belongs to a different account, else None.
    `mine` is the plugin's account; for a token it is looked up only when another entry holds a different token."""
    others = [
        (other, site)
        for other, site in discover(cwd, environ)
        if other != PLUGIN_OWN and other != mine_token
    ]
    if not others:
        _log(state, "single-credential")
        return None

    if mine is None and mine_token:
        mine = _cached_identity(state, mine_token)
        if mine is None:
            if time_left() < IDENTITY_MIN_SECONDS:
                _log(state, "identity-skipped-for-time")
                return None
            code, mine = ask_identity(mine_token)
            if not mine:
                _log(state, "unresolved-hook-identity", f"http={code}")
                return None
            _remember_identity(state, mine_token, mine)
    if not mine:
        return None

    seen: set[str] = set()
    for other, site in others:
        if other in seen:
            continue
        seen.add(other)
        theirs = _cached_identity(state, other)
        if theirs is None:
            if time_left() < IDENTITY_MIN_SECONDS:
                _log(state, "identity-skipped-for-time")
                return None
            code, theirs = ask_identity(other)
            if not theirs:
                _log(state, "unresolved-server-identity", f"http={code}")
                continue
            _remember_identity(state, other, theirs)
        if theirs != mine:
            _log(state, "refused", f"{mine} vs {theirs} in {site}")
            return refusal(mine, theirs, site, signed_in), True
    _log(state, "same-account")
    return None


def _decide_windows(state, cwd: str, environ) -> tuple[str | None, bool]:
    """Windows: the token file only. Only a read that answered "nothing stored" counts as no token."""
    kind, value = credential(step_budget(WINDOWS_CHECK_TIMEOUT_SECONDS))
    if kind == "token":
        return two_accounts(state, cwd, environ, value, None, False) or (None, False)
    if (kind, value) == ("none", "absent"):
        _log(state, "no-credential")
        return WINDOWS_NOTICE, False
    _log(state, "token-read-unanswered", value)
    return None, False


def decide(payload: dict, environ) -> tuple[str | None, bool]:
    """`(what to say, whether it is a refusal)`. `(None, False)` is silence."""
    _DEADLINE["end"] = time.monotonic() + CHECK_DEADLINE_SECONDS
    session_id = str(payload.get("session_id") or "")
    state = _state_dir(session_id) if session_id else None
    cwd = str(payload.get("cwd") or "")

    if os.name == "nt":
        return _decide_windows(state, cwd, environ)

    held, connected, _token_stored = status(step_budget(STATUS_SECONDS))

    if held == "live":
        # `whoami` checks the sign-in, renews its key if refused, and gives the account.
        who = whoami(step_budget(WHOAMI_TIMEOUT_SECONDS))
        if who[0] == "none" and who[1] == "ended":
            _log(state, "sign-in-ended")
            return ENDED, False
        if who[0] == "me":
            verdict = two_accounts(state, cwd, environ, None, who[1], True)
            if verdict:
                return verdict
        else:
            _log(state, "unresolved-sign-in", who[1])
        if claude_code_too_old(environ):
            _log(state, "client-too-old")
            return UNSUPPORTED_CLIENT, False
        if expiry_warning_due(connected, time.time()):
            _log(state, "sign-in-ends-soon")
            return EXPIRY_WARNING, False
        _log(state, "signed-in")
        return None, False

    if held == "ended":
        _log(state, "sign-in-ended")
        return ENDED, False

    if held == "token":
        kind, value = credential(step_budget(STATUS_SECONDS))
        if kind != "token":
            _log(state, "token-unresolved", kind)
            return None, False
        return two_accounts(state, cwd, environ, value, None, False) or (None, False)

    if held == "unreadable":
        _log(state, "store-unreadable")
        return UNREADABLE, False
    if held == "absent":
        if (environ.get(TOKEN_ENV) or "").strip():
            _log(state, "store-empty")
            return STORE_EMPTY, False
        _log(state, "no-credential")
        return NOT_CONNECTED, False

    # No answer from the auth program: say nothing.
    _log(state, "auth-unavailable")
    return None, False


def main() -> int:
    """Print at most one object and exit 0. The switch is checked first and turns off both checks."""
    try:
        try:
            raw = sys.stdin.read()
        except BaseException:  # noqa: BLE001 - reading stdin must never decide anything
            raw = ""

        if not switched_on(HOOK_NAME, os.environ):
            return 0

        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}

        message, refused = decide(payload, os.environ)
        if message is None:
            return 0

        emitted = {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": message,
            }
        }
        if refused:
            # `additionalContext` reaches the model; `continue: false` halts the session.
            emitted["continue"] = False
            emitted["stopReason"] = message
        print(json.dumps(emitted))
        return 0
    except BaseException:  # noqa: BLE001
        return 0


if __name__ == "__main__":
    sys.exit(main())
