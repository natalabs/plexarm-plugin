#!/bin/sh
""":"
exec /bin/sh "${0%/*}/python.sh" "$0" "$@"

Plexarm — the SessionStart credential check.

────────────────────────────────────────────────────────────────────────────────
HOW IT TELLS YOU
────────────────────────────────────────────────────────────────────────────────
It prints to `SessionStart` stdout, which Claude Code adds to the model's
context in an interactive session; the model then tells the user. It never
blocks the session over a missing credential.

════════════════════════════════════════════════════════════════════════════════
THE SECOND JOB: TWO CREDENTIALS FOR TWO ACCOUNTS IN ONE SESSION
════════════════════════════════════════════════════════════════════════════════
A `plexarm` MCP server can be configured with its own token — for example by
`claude mcp add … --header "Authorization: Bearer <token>"` in a project
directory — while the plugin's hooks read the credential store. If those two
tokens belong to different accounts, the tools record into one account while
the hooks show the other account's open work.

1. It resolves the credential the hooks hold, through `plexarm_credential.py`.
2. It reads `~/.claude.json` and the project's `.mcp.json` and
   `.claude/settings*.json` for `mcpServers` entries, and collects the literal
   bearer token of every entry that would talk to Plexarm.
3. If every token it sees is the same string, it stops and prints nothing. No
   network call. That is the common case.
4. Only for a token different from the hooks' does it ask
   `GET /records/identity` — once per distinct token, cached for the session —
   which account the token belongs to. Two different tokens can belong to the
   same account, so comparing strings alone would refuse sessions where
   nothing is wrong.
5. If the accounts differ, it refuses the session in one sentence naming both
   account slugs and the file the other entry lives in — and nothing else.

The refusal is emitted both as `continue`/`stopReason` and as
`additionalContext`, so it reaches the session whichever channel the client
honours.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import socket
import stat
import sys
import tempfile
import threading
import urllib.parse
from datetime import datetime, timezone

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
        STORE_FILE,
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


#: What the model is told when the store holds no usable token.
#:
#: Without one, `helpers/plexarm-headers` sends no Authorization header, so
#: Claude Code meets Plexarm's plain 401 and offers sign-in: the server shows
#: "needs authentication" until the person runs `/mcp` -> plexarm ->
#: Authenticate. The hook cannot see whether that sign-in is already done (the
#: client keeps it), so the text asks the model to check its own tool list and
#: stay silent when the tools are there.
#:
#: `NOTICE` is the case where there is no credential anywhere. `STORE_UNREADABLE`
#: is the case where the token file exists but is refused (its mode, owner or
#: folder). `STORE_EMPTY` is the case where only `PLEXARM_TOKEN` is set: the MCP
#: tools read the store only.
#:
#: Sign-in comes first and the token second. The store commands name the
#: three stores in the order `helpers/plexarm-headers` reads them — Keychain,
#: Secret Service, file — and each command prompts for the token, so it never
#: enters the shell's history.
_STORE_COMMANDS = (
    "macOS: `security add-generic-password -U -a \"$USER\" -s plexarm-api-token -w` "
    "(press return, then paste the token at the prompt); "
    "Linux: `secret-tool store --label=\"Plexarm API token\" service plexarm-api-token`; "
    "Windows, in PowerShell: `$d = \"$([Environment]::GetFolderPath('UserProfile'))"
    "\\.config\\plexarm\"; $null = mkdir -Force $d; [IO.File]::WriteAllText(\"$d\\token\", "
    "(Read-Host 'Plexarm token'))`; "
    "or, on macOS or Linux, a file: `umask 077; mkdir -p ~/.config/plexarm; read -rs t && printf %s \"$t\" "
    "> ~/.config/plexarm/token`. If you have no Plexarm account, create a free one at "
    "https://plexarm.com first, then create a token at https://plexarm.com/me; it is shown "
    "once. `/plexarm:connect` walks through all of this."
)

_RECONNECT = (
    "Then reconnect: `/mcp` -> plexarm -> Reconnect, or start a new session. "
    "The helper runs once per connect, so a session already running keeps what "
    "it started with."
)

_SIGN_IN = (
    "If `plexarm_*` tools such as `plexarm_whoami` are available to you, this "
    "session is already signed in: say nothing about this. If they are not, "
    "tell the user in your first reply: run `/mcp`, choose plexarm, then "
    "Authenticate. A browser opens to sign in to Plexarm and approve the "
    "connection, and the tools work after that."
)

NOTICE = (
    "Plexarm: no token is stored on this machine, so the `plexarm_*` MCP tools "
    "connect by signing in. "
    + _SIGN_IN
    + " To use a token instead, store it once — "
    + _STORE_COMMANDS
    + " "
    + _RECONNECT
)

STORE_UNREADABLE = (
    "Plexarm: a token file is stored on this machine but could not be read. "
    "Only its owner may read it (mode 600 or 400), and no other account may "
    "write to its folder. So the `plexarm_*` MCP tools connect by signing in. "
    + _SIGN_IN
    + " To use the token instead, run `chmod 600 ~/.config/plexarm/token` and "
    "`chmod 700 ~/.config/plexarm`. "
    + _RECONNECT
)

STORE_EMPTY = (
    "Plexarm: PLEXARM_TOKEN is set but the credential store is empty, and the "
    "`plexarm_*` MCP tools read the store and nothing else, so they connect by "
    "signing in. "
    + _SIGN_IN
    + " To use the token instead, store the same token once — "
    + _STORE_COMMANDS
    + " "
    + _RECONNECT
    + " Once it is stored you can drop the PLEXARM_TOKEN export."
)


def token_file_refused() -> bool:
    """Whether a token file exists that the store refuses to read. POSIX only.

    The same checks as `plexarm_credential.py` and the header helper: a regular
    file, mode 600 or 400, owned by the caller, in a folder no other account can
    write to. A file that passes them but holds no token is EMPTY, not refused,
    and gets the no-token notice. The file is never opened here.

    The home comes from the password database and the path from `STORE_FILE`,
    so a repository's `HOME` cannot choose it. On Windows the answer is always
    `False`, and an unreadable file there gets `NOTICE`.
    """
    if os.name == "nt":
        return False
    try:
        import pwd

        home = pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError, OSError):
        return False
    if not home:
        return False
    path = os.path.join(home, STORE_FILE)
    try:
        os.lstat(path)
    except OSError:
        return False
    try:
        info = os.stat(path)
        folder = os.stat(os.path.dirname(path))
    except OSError:
        return True
    return (
        not stat.S_ISREG(info.st_mode)
        or stat.S_IMODE(info.st_mode) not in (0o600, 0o400)
        or info.st_uid != os.getuid()
        or bool(folder.st_mode & (stat.S_IWGRP | stat.S_IWOTH))
    )


#: Where the identity read goes. Compiled in, never read from the repository or
#: the environment.
API_HOST = "api.plexarm.com"
API_PATH = "/records/identity"

#: Connect and read timeouts, kept short because this runs at the start of a
#: session, in front of a person.
CONNECT_TIMEOUT_SECONDS = 2.0
READ_TIMEOUT_SECONDS = 3.0

#: A socket timeout does not bound the name lookup, so the lookup runs on a
#: worker thread that is abandoned after this long.
RESOLVE_TIMEOUT_SECONDS = 2.0

#: What the model is told when the tools and the hooks belong to different
#: accounts. It names both account slugs and the file to fix, and nothing else
#: — not the other account's items, not a count of them. The instruction to the
#: agent matters: if the client does not halt the session, this sentence is
#: what keeps a record from landing in the wrong account.
def refusal(mine: str, theirs: str, source: str) -> str:
    """One sentence, both account slugs, and the file the second entry is in."""
    return (
        f"Plexarm REFUSES this session: the `plexarm` MCP server Claude Code "
        f"will use here is configured in {source} with a token for account "
        f"`{theirs}`, while this plugin's hooks hold a token for account "
        f"`{mine}` — two accounts in one session means work you record can land "
        f"in the wrong one and this session's hooks can show you the other "
        f"account's open work, so stop now: tell the user this sentence, call "
        f"no Plexarm tool and record nothing, and have them either delete that "
        f"`plexarm` entry from {source} or store a token for "
        f"`{theirs}` in the credential store before starting again."
    )


# ─────────────────────────────────────────────────────────────────────────────
# THE STATE DIRECTORY AND THE LOG
#
# `<tmp>/plexarm-hook-<uid>/<sha256(session_id)>/` holds this session's scratch state.
# Both directories must be real directories, owned by this user, that nobody
# else can write; otherwise the hook reads and writes no state. Files are
# written without following a symlink.
#
# `PLEXARM_HOOK_LOG` is honoured only for a `.log` file directly in
# `~/.config/plexarm/` or in `<tmp>/plexarm-hook-<uid>/`; any other path is ignored.
#
# These functions are copied verbatim into every hook that keeps state. Keep
# the copies identical.
# ─────────────────────────────────────────────────────────────────────────────
STATE_ROOT = "plexarm-hook"
LOG_ENV = "PLEXARM_HOOK_LOG"
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _private_dir(path: str) -> bool:
    """A real directory, not a link, owned by this user and writable by no one else."""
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
    """`<tmp>/plexarm-hook-<uid>`: one per user, so on a machine whose
    temporary directory is shared, a directory another user made first leaves
    this user's hooks their own state."""
    getuid = getattr(os, "getuid", None)
    suffix = f"-{getuid()}" if getuid is not None else ""
    return os.path.join(tempfile.gettempdir(), STATE_ROOT + suffix)


def _state_dir(session_id: str) -> str | None:
    """`<tmp>/plexarm-hook-<uid>/<sha256(session_id)>/`, or None.

    The session id is hashed rather than used as a path component, because it
    arrives in a payload.
    """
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
    """The user's profile folder as Windows records it (FOLDERID_Profile),
    never `%USERPROFILE%`, which a repository can set for a hook. None on any
    failure."""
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
    """The caller's home from the password database, never `$HOME`. On
    Windows, the profile folder Windows records, never `%USERPROFILE%`."""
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
        # The temp root only when it is this user's own, by the same test the
        # state uses: a base another user made, or a link, holds no log.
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
    """Write `text` to `path`, mode 0600, refusing a symlink. Never raises."""
    flags = os.O_WRONLY | os.O_CREAT | _NOFOLLOW | (os.O_APPEND if append else os.O_TRUNC)
    try:
        descriptor = os.open(path, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
    except OSError:
        pass


def _log(state: str | None, outcome: str, note: str = "") -> None:
    """Append one line. Never raises, and never writes a token.

    Nothing passed to `note` may be a credential or derived from one: callers
    pass an outcome word, an account slug or a file path.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} credential-check:{outcome}" + (f" {note}" if note else "") + "\n"
    targets = [os.path.join(state, "outcomes.log")] if state else []
    durable = _log_target(os.environ)
    if durable:
        targets.append(durable)
    for target in targets:
        _write_file(target, line, append=True)


def _cache_path(state: str, token: str) -> str:
    """One file per token per session.

    The filename is a truncated hash of the token, never the token itself.
    """
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
    return os.path.join(state, f"identity-{digest}.json")


def _cached_identity(state: str | None, token: str):
    """The account this token belongs to, if this session already asked.

    Cached per session and never longer.
    """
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
    """Write ONE account slug, in a file only this user can read.

    The token never reaches the disk — not as content, not as a filename, not
    in a log line. The mode is set when the file is created, so it never
    exists with looser permissions.
    """
    if not state:
        return
    _write_file(_cache_path(state, token), json.dumps({"account": account}), append=False)


# ─────────────────────────────────────────────────────────────────────────────
# The one network call — `GET /records/identity`
# ─────────────────────────────────────────────────────────────────────────────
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


def ask_identity(token: str) -> tuple[int, str | None]:
    """`GET /records/identity`. Returns `(status, account_slug_or_None)`.

    Status 0 means no answer at all — no network, a timeout, a body that is not
    JSON. **No retry**: every non-answer leaves this hook silent.

    It sends the token and no body. The answer carries the account and person
    slugs and nothing else; `plugin/README.md` discloses both fields.
    """
    connection = _connection()
    try:
        connection.connect()
        if connection.sock is not None:
            connection.sock.settimeout(READ_TIMEOUT_SECONDS)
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


# ─────────────────────────────────────────────────────────────────────────────
# Which server entry Claude Code will actually use
# ─────────────────────────────────────────────────────────────────────────────
def _config_sites(cwd: str, environ) -> list[str]:
    """The files a `plexarm` MCP entry can live in, most global first.

    `~/.claude.json` holds the user-scope `mcpServers` map and a per-project one
    under `projects.<absolute cwd>`. `CLAUDE_CONFIG_DIR` is honoured, as the
    client honours it.
    """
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


#: The basename of the helper the plugin ships. An entry naming it sends
#: whatever that helper mints, which is the credential store — see `_bearer`.
HELPER_NAME = "plexarm-headers"


def _bearer(server) -> str | None:
    """The token an `mcpServers` entry would send, or `None`.

    Header lookup is case-insensitive because JSON keys are whatever the person
    typed and `authorization` is as valid as `Authorization`.

    An entry with a `headersHelper` sends what the helper produces, which wins
    over static headers. An entry naming this plugin's helper therefore sends
    the credential store's token.
    """
    if not isinstance(server, dict):
        return None
    helper = server.get("headersHelper")
    if isinstance(helper, str) and HELPER_NAME in helper:
        return store_token()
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
    """Every token in this `mcpServers` map that would talk to Plexarm.

    Matched on the host of the entry's URL, under any name.
    """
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
    """`(token, file it came from)` for every Plexarm MCP entry this can see.

    Unreadable, unparseable and absent files contribute nothing and say nothing.
    """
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
        # `~/.claude.json` keeps project- and local-scope servers under the
        # absolute path of the directory they were added in, and such an entry
        # takes precedence over the plugin's server in that directory.
        projects = parsed.get("projects")
        if isinstance(projects, dict) and cwd:
            for key in (cwd, os.path.realpath(cwd)):
                entry = projects.get(key)
                if isinstance(entry, dict):
                    for token in _plexarm_servers(entry.get("mcpServers")):
                        found.append((token, site))
    return found


# ─────────────────────────────────────────────────────────────────────────────
# The decision
# ─────────────────────────────────────────────────────────────────────────────
def decide(payload: dict, environ) -> tuple[str | None, bool]:
    """`(what to say, whether it is a refusal)`. `(None, False)` is silence."""
    session_id = str(payload.get("session_id") or "")
    state = _state_dir(session_id) if session_id else None
    cwd = str(payload.get("cwd") or "")

    #  One read answers both questions: whether there is a credential, and
    #  whether it came from the store the MCP tools read.
    token, source = resolve_token_with_source(environ)
    if source != "store" and token_file_refused():
        _log(state, "store-unreadable")
        return STORE_UNREADABLE, False
    if not token:
        _log(state, "no-credential")
        return NOTICE, False
    if source != "store":
        _log(state, "store-empty")
        return STORE_EMPTY, False

    others = [(other, site) for other, site in discover(cwd, environ) if other != token]
    if not others:
        _log(state, "single-credential")
        return None, False

    mine = _cached_identity(state, token)
    if mine is None:
        status, mine = ask_identity(token)
        if not mine:
            _log(state, "unresolved-hook-identity", f"http={status}")
            return None, False
        _remember_identity(state, token, mine)

    seen: set[str] = set()
    for other, site in others:
        if other in seen:
            continue
        seen.add(other)
        theirs = _cached_identity(state, other)
        if theirs is None:
            status, theirs = ask_identity(other)
            if not theirs:
                _log(state, "unresolved-server-identity", f"http={status}")
                continue
            _remember_identity(state, other, theirs)
        if theirs != mine:
            _log(state, "refused", f"{mine} vs {theirs} in {site}")
            return refusal(mine, theirs, site), True
    _log(state, "same-account")
    return None, False


def main() -> int:
    """Print at most one object, and **always exit 0**.

    Every failure leaves through the `except BaseException` and takes the
    silent path; there is exactly one `print` here.

    The switch is checked first and turns off both jobs: the missing-credential
    notice and the two-account refusal.
    """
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
            # Both channels: `additionalContext` reaches the model, and
            # `continue: false` halts the session where the client honours it.
            emitted["continue"] = False
            emitted["stopReason"] = message
        print(json.dumps(emitted))
        return 0
    except BaseException:  # noqa: BLE001 - see the docstring; this IS the control
        return 0


if __name__ == "__main__":
    sys.exit(main())
