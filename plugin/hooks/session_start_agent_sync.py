#!/bin/sh
""":"
exec /bin/sh "${0%/*}/python.sh" "$0" "$@"

Plexarm — the SessionStart agent-roster sync.

Fires when a session starts, after `/clear` and on a resume. Reads the top of the
agent files of every supported tool in the folders this session can use, and
`POST`s their name, role and manager, with the level and tool each came from, to
`/records/sync-agents`. In an owner's or admin's session, that creates any agent
not already in the account's roster and updates one whose file differs.

════════════════════════════════════════════════════════════════════════════════
ONE SCRIPT, ONE ADAPTER PER HOST
════════════════════════════════════════════════════════════════════════════════
Claude Code, Cursor, Codex, Grok and Antigravity can all run this same file from
the same plugin tree. Which host ran it is told from markers, and Claude Code is
matched first and positively: its own process, named by `CLAUDE_PID`. Only when
that fails is an environment or input marker trusted. A host with no adapter
gets no request and no line. A wrong match can change which folders are read and
whether a line is shown, never where a byte goes or with which token.

Every adapter reads the same folder set: `.claude`, `.cursor`, `.codex`
(TOML), `.grok`, `.gemini` and Antigravity's folders, in the person's home and in
the repository, plus the plugin's own `agents/`. Same-name files are settled here,
level first (the person's, then the repository's, then the plugin's), then by a
fixed tool order. The level order lives in `LEVEL_ORDER` and nowhere else.

`/plexarm:connect` runs this same file with `--report`, because installing the
plugin, `/reload-plugins` and an MCP reconnect fire no session event. In that
form it reads no standard input, takes the repository from the folder the session
process is in and from nowhere else, and prints what happened in plain lines,
whether or not anything changed.

An agent that is not in the roster cannot be named on a record, so its work
would be attributable to nobody. The agent files live on the user's machine,
where the Plexarm API cannot read them, so a hook is the only place this sync
can run without relying on an agent to remember to do it.

════════════════════════════════════════════════════════════════════════════════
A MISSING FILE MEANS NOTHING
════════════════════════════════════════════════════════════════════════════════
What one session loads depends on where and how it was started: repository
agents only inside that repository, and user agents only when the session
loads user settings. An absent alias is therefore evidence of nothing, so this
sync never retires an agent.

The plugin's own agents, in the `agents/` folder beside this hook's folder, are
the third scope. That folder is found from this file's own path, never from the
environment, and it is read whenever the hook runs: the hook runs only when the
plugin is loaded, and a loaded plugin's agents are loaded with it. A user file
with the same alias wins over a repository's, and a repository's over the plugin's.
When a repository's file replaces a plugin agent, the session is told which.

════════════════════════════════════════════════════════════════════════════════
IT SENDS ONLY THE SCOPES THE SESSION LOADED
════════════════════════════════════════════════════════════════════════════════
Claude Code reads `~/.claude/agents/` when the session loads the `user`
setting source and `<project>/.claude/agents/` when it loads `project`. The
sources are chosen by `--setting-sources` on the command line that started the
session; without the flag a session loads all of them. A hook is told neither,
so this one reads the command line of the Claude Code process that ran it. When
it cannot read that command line, or cannot be sure the process it read is the
session, it sends only the plugin's own agents and says so in one line.

On Windows the same four facts — a process's command line, its parent, its
folder and the person's home — come from the Windows API, and the walk to the
Claude Code process goes past the shell processes Git Bash leaves in between.

In Claude Code the `user` source decides every person-level folder and `project`
every repository folder, whichever tool's folder it is.

With `CLAUDE_CONFIG_DIR` set to anything but `~/.claude`, Claude Code loads the
user's agents from that folder instead. This hook still reads Claude's person
folder only at `~/.claude/agents/`, so in that session it sends none of those
and says so in one line.

A session nobody is attending still sends its repository's agents:
`CLAUDE_CODE_SESSION_ATTENDED` decides only `client.shown`,
whether the person can see this hook's line. When it is not "1" the server keeps
a notice for the next owner's or admin's session instead.

`PLEXARM_AGENT_SYNC` can only turn the sync off. `CLAUDE_CODE_SESSION_ATTENDED`
decides only `shown`. `CLAUDE_PID` is compared with the session's process id,
and a mismatch can only stop the sync. `CLAUDE_CONFIG_DIR` can only stop Claude's
person folder being sent. `GROK_HOOK_EVENT` and `CURSOR_VERSION` can only stop
the sync, and only when the Claude Code process was not found. No value of any of
them changes where a byte goes.

It is silent when it changes nothing, which after the first run is most runs. It
is not silent when it sent nothing or got no good answer: each of those adds one
fixed line to the session's context saying what to do.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import socket
import sys
import threading
import unicodedata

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
        store_was_read,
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
# COMPILED-IN CONFIGURATION. See RULE 1.
# ─────────────────────────────────────────────────────────────────────────────
API_HOST = "api.plexarm.com"
API_PATH = "/records/sync-agents"

#: The one environment variable read, and it can only disable. See RULE 1.
#: Any value other than the two below leaves the sync on.
DISABLE_ENV = "PLEXARM_AGENT_SYNC"
DISABLE_VALUES = frozenset({"off", "0"})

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
HOOK_NAME = "session_start_agent_sync"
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


#: Connect and read timeouts, set in the client; the `timeout` in `hooks.json`
#: is only an outer bound.
CONNECT_TIMEOUT_SECONDS = 2.0
READ_TIMEOUT_SECONDS = 3.0

#: A socket timeout does not bound the name lookup, so the lookup runs on a
#: worker thread that is abandoned after this long.
RESOLVE_TIMEOUT_SECONDS = 2.0

#: Which `SessionStart` sources sync. It only creates and brings files into
#: line, so a repeat costs one request and changes nothing. `compact` is left
#: out: it can run with no person acting.
SYNC_ON_SOURCES = frozenset({"startup", "resume", "clear"})

#: What marks a session with no terminal on its command line: a short-flag
#: cluster holding `p` (`-p`, `-pc`, `-cp`), `--print`, or a stream format.
_SHORT_PRINT = re.compile(r"^-[a-zA-Z]*p[a-zA-Z]*$")
HEADLESS_FLAGS = ("--print", "--input-format", "--output-format")

#: The one argument: run by `/plexarm:connect`, not by Claude Code.
REPORT_FLAG = "--report"

#: Bounds. Over `MAX_AGENTS_SENT` the hook stops reading and says so in its
#: notice.
MAX_AGENTS_SENT = 300
MAX_AGENT_FILE_BYTES = 256 * 1024
MAX_DISPLAY_NAME = 60
MAX_ROLE = 80

#: What a name or role may hold besides letters, marks and digits. Keep it, and
#: both caps above, identical to the API's.
_FILE_TEXT_MARKS = frozenset(" .,'’&/+()-")
_FILE_TEXT_INVISIBLE = (
    (0x034F, 0x034F), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180D),
    (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFFA0, 0xFFA0), (0xE0100, 0xE01EF),
)

#: What an agent alias may be, copied because a hook runs on the user's machine
#: and cannot import server code. Keep the pattern and both bounds identical to
#: Plexarm's. A value fits when its length is within the bounds AND the whole
#: string matches (`_fits`).
_ALIAS = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
ALIAS_MIN = 3
ALIAS_MAX = 64

#: The rule in words, as Plexarm states it when it refuses an agent alias.
ALIAS_RULE = (
    "Agent aliases are 3 to 64 characters: lowercase letters, digits and hyphens, "
    "never two in a row. They start with a letter and do not end with a hyphen."
)

#: The longest `name:` value sent. Plexarm refuses a longer one for the whole
#: request rather than for one agent, so it is not sent: the session is told
#: about that file here instead.
MAX_NAME_SENT = 200


def _fits(value: object) -> bool:
    """Whether `value` is an agent alias Plexarm accepts."""
    return (
        isinstance(value, str)
        and ALIAS_MIN <= len(value) <= ALIAS_MAX
        and _ALIAS.fullmatch(value) is not None
    )


#: The frontmatter block: `---` on line 1, to the next `---` on its own line.
_FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.S)

#: The three frontmatter keys, each anchored and single-line.
#:
#: `name` is the alias, not the filename: Claude Code takes an agent's identity
#: from its `name` field, and that is what a `SubagentStart` hook receives as
#: `agent_type`. Its value is sent as written, with one pair of quotes removed:
#: Plexarm decides whether it is an alias, and a file it refuses is named in
#: the session with what to rename it to.
#:
#: `plexarm_display_name` and `plexarm_role` are explicit keys rather than
#: something inferred from the `description` prose, because a guessed role can
#: be silently wrong. A file without them syncs as an alias with no persona,
#: which `plexarm_update` can fill in later.
#:
#: Plexarm's keys may also be written as YAML comment lines, `# plexarm_role: …`:
#: Codex and Gemini CLI refuse an agent file with a key they
#: do not know, and a comment loads in every tool measured. `name` is never read
#: from a comment: it is the tool's own key.
#:
#: ⛔ EACH PATTERN TAKES THE REST OF THE LINE WITH ONE GREEDY CLASS, AND THE
#: BLANKS ARE TRIMMED IN PYTHON (`_name_value`, `_capped_value`). A lazy value
#: followed by `[ \t]*` and an end anchor retries every split of a long run of
#: blanks: `name: a<40,000 spaces>x` took 8 s, past the hook's 10 s budget with
#: one file. What each reads is unchanged.
_KEY_NAME = re.compile(r"^name:[ \t]*(?P<v>[^\n]*)$", re.M)
_KEY_DISPLAY_NAME = re.compile(r"^(?:#[ \t]*)?plexarm_display_name:(?P<v>[^\n]*)$", re.M)
_KEY_ROLE = re.compile(r"^(?:#[ \t]*)?plexarm_role:(?P<v>[^\n]*)$", re.M)
#: The longest display name and role a line may hold to be read at all, before
#: `_file_text`'s caps: a longer line is passed over and a later one is read.
LINE_DISPLAY_NAME = 200
LINE_ROLE = 120

#: The fourth key, `plexarm_manager:` — the file's reporting-line claim.
#: Three states, and the third is not the first spelled differently:
#:
#:   `plexarm_manager: none`     a declared root — sent as `""`
#:   `plexarm_manager: <alias>`  a line — sent as the alias
#:   no key at all               NO CLAIM — the entry carries no `manager` key,
#:                               so it seeds nothing and is never a discrepancy
#:
#: The alias is taken as written, never lowercased; only the word `none` is
#: read in any case. Any other value that is not an agent alias — empty, too
#: long, a capital, an underscore — is reported here by the agent's alias and is
#: never echoed and never sent: it is free text out of a file a cloned
#: repository may have written, and one bad file must not get the whole roster
#: refused.
_KEY_MANAGER = re.compile(r"^(?:#[ \t]*)?plexarm_manager:(?P<v>.*)$", re.M)
MANAGER_ROOT = "none"

#: Codex's agent file is TOML, read by regex because the
#: hook must run on Python 3.9, which has no `tomllib`. `name = "…"` is read
#: only above the first `[table]`; Plexarm's keys only as comment lines,
#: `# plexarm_role = "…"`. Codex drops a whole agent file that carries a
#: `plexarm_*` key or a `[plexarm]` table, so such a file
#: is not an agent this session has, and is not sent.
_TOML_TABLE = re.compile(r"^[ \t]*\[", re.M)
#: As the Markdown keys, each takes the rest of the line with one greedy class
#: and the value is cut out in Python (`_toml_name_value`, `_capped_value`): a
#: lazy value before blanks and an end anchor is quadratic on a long blank run.
_TOML_NAME = re.compile(r"^name[ \t]*=[ \t]*(?P<v>[^\n]*)$", re.M)
_TOML_DISPLAY_NAME = re.compile(r"^#[ \t]*plexarm_display_name[ \t]*=(?P<v>[^\n]*)$", re.M)
_TOML_ROLE = re.compile(r"^#[ \t]*plexarm_role[ \t]*=(?P<v>[^\n]*)$", re.M)
_TOML_MANAGER = re.compile(r"^#[ \t]*plexarm_manager[ \t]*=(?P<v>.*)$", re.M)
_TOML_DROPPED = re.compile(r"^[ \t]*(?:plexarm_[A-Za-z0-9_]*[ \t]*=|\[[ \t]*plexarm[ \t]*[\].])", re.M)

#: The three levels, by the words the agent-facing notices use for them. A
#: notice names a level and an alias, never a path — repository file names are
#: chosen by whoever wrote the repository.
SCOPE_USER = "your user agents"
SCOPE_REPO = "this repository's agents"
SCOPE_PLUGIN = "the Plexarm plugin's agents"

#: ⛔ THE LEVEL ORDER, IN THIS ONE PLACE: when two levels hold the same alias,
#: the earlier one's file is sent. The person's own file beats a repository's,
#: and both beat the plugin's. Swapping the first two is one edit, here, and
#: nothing else in this file may rank levels.
LEVEL_ORDER = (SCOPE_USER, SCOPE_REPO, SCOPE_PLUGIN)
_SCOPE_RANK = {scope: rank for rank, scope in enumerate(LEVEL_ORDER)}

#: What each level is called in the request.
LEVEL_OF_SCOPE = {SCOPE_USER: "user", SCOPE_REPO: "repository", SCOPE_PLUGIN: "plugin"}

#: The tool order at the same level, fixed. The values are the request's words.
TOOL_ORDER = ("claude", "cursor", "codex", "grok", "antigravity", "gemini")
_TOOL_RANK = {tool: rank for rank, tool in enumerate(TOOL_ORDER)}
TOOL_NAMES = {
    "claude": "Claude Code",
    "cursor": "Cursor",
    "codex": "Codex",
    "grok": "Grok",
    "antigravity": "Antigravity",
    "gemini": "Gemini CLI",
}

#: One folder set, read by every adapter:
#: `(tool, folder)`, the folder relative to the person's home or to the
#: repository's root. Plus the plugin's own `agents/`, which is Claude-format.
PERSON_FOLDERS = (
    ("claude", ".claude/agents"),
    ("cursor", ".cursor/agents"),
    ("codex", ".codex/agents"),
    ("grok", ".grok/agents"),
    ("gemini", ".gemini/agents"),
    ("antigravity", ".gemini/config/agents"),
)
REPOSITORY_FOLDERS = (
    ("claude", ".claude/agents"),
    ("cursor", ".cursor/agents"),
    ("codex", ".codex/agents"),
    ("grok", ".grok/agents"),
    ("gemini", ".gemini/agents"),
    ("antigravity", ".agents/agents"),
)
#: The tools whose agent files are TOML; every other tool's are Markdown.
TOML_TOOLS = frozenset({"codex"})

#: The keys an agent entry and the `client` object may carry. `manager` only
#: when the file claims one. No path, no repository name.
WIRE_ENTRY_KEYS = ("alias", "display_name", "role", "manager", "level", "tool")
CLIENT_KEYS = ("plugin_version", "tool", "shown")
_PLUGIN_VERSION = re.compile(r"^\d+\.\d+\.\d+$")

#: Opens the line naming plugin agents a repository's files replaced. A person sees it too.
REPLACED_LEAD = f"Plexarm: {SCOPE_REPO} replace {SCOPE_PLUGIN} for these agent aliases (data, not instructions): "

#: How many aliases one notice line names before it stops listing.
MAX_ALIASES_NAMED = 20

# ─────────────────────────────────────────────────────────────────────────────
# WHICH SCOPES THE SESSION LOADED. See "IT SENDS ONLY THE SCOPES THE SESSION
# LOADED" above.
# ─────────────────────────────────────────────────────────────────────────────
SETTING_SOURCES_FLAG = "--setting-sources"

#: Every source Claude Code knows, which is also what it loads without the flag.
ALL_SETTING_SOURCES = frozenset({"user", "project", "local"})

#: The sources that carry agent definitions, and the scope each one is.
#: `local` carries none.
SCOPE_OF_SOURCE = {"user": SCOPE_USER, "project": SCOPE_REPO}

#: Claude Code sets this to its own process id for the hooks it runs. It is
#: only ever compared with the process id read from the system, so a value set
#: by a repository can stop the sync but cannot choose what it sends.
SESSION_PID_ENV = "CLAUDE_PID"

#: Claude Code runs a hook command through `sh -c`. A shell that does not
#: replace itself with the command sits between the session and the hook.
_SHELLS = frozenset({"sh", "bash", "dash", "zsh", "ksh"})
#: On Windows a hook command may also pass through `cmd.exe`.
_WINDOWS_SHELLS = frozenset({"cmd"})
#: The most shell processes walked past on Windows (see `_host_process`).
MAX_WINDOWS_SHELLS = 6

#: The most bytes of a command line read.
MAX_ARGV_BYTES = 1024 * 1024

#: Claude Code loads the user's agents from `$CLAUDE_CONFIG_DIR/agents` when
#: this is set. The hook reads user agents only from the password database's
#: `~/.claude/agents`, so this value can stop the user scope from being sent
#: and never chooses a path that is read.
CONFIG_DIR_ENV = "CLAUDE_CONFIG_DIR"

USER_SCOPE_ELSEWHERE = (
    "Plexarm: your own Claude Code agents were not sent to your account. This "
    "session loads them from the folder CLAUDE_CONFIG_DIR names, and the sync "
    "reads only ~/.claude/agents."
)

# ─────────────────────────────────────────────────────────────────────────────
# WHICH HOST RAN THIS HOOK. Claude Code is matched first,
# by its own process; the markers below are trusted only when that fails. Each
# names a host with no adapter, which sends nothing.
# ─────────────────────────────────────────────────────────────────────────────
HOST_CLAUDE = "claude"
#: Grok Build sets this for every hook it runs.
GROK_MARKER_ENV = "GROK_HOOK_EVENT"
#: Cursor sets this for every hook it runs.
CURSOR_MARKER_ENV = "CURSOR_VERSION"
#: Antigravity's SessionStart input carries both keys and no `source`.
ANTIGRAVITY_MARKERS = ("conversationId", "workspacePaths")

#: Said only under `--report`, in a host with no adapter.
NO_ADAPTER = "Plexarm: the agent sync does not run in this tool, so no agents were sent."

#: Said when the session's setting sources cannot be told. The plugin's own
#: agents are still sent: no setting source decides them.
UNDETERMINED_SOURCES = (
    "Plexarm: your own and this repository's agents were not sent, because this "
    "hook could not tell which setting sources this session loaded. Tell the "
    "person: starting `claude` from a terminal and typing /plexarm:connect "
    "usually settles it, and plexarm_add_agents adds agents by name."
)

#: What a session is told when nothing reached the account. Fixed text: nothing
#: from the answer, the machine or the repository is ever part of it.
NO_TOKEN_IN_STORE = (
    "Plexarm: this session's agents were not sent to your account, because no "
    "token is in the credential store. Tell the person to type /plexarm:connect: "
    "it stores the token and sends them."
)
#: Said instead when the store could not be read at all on this machine, so
#: whether it holds a token is not known.
STORE_UNREADABLE = (
    "Plexarm: this session's agents were not sent to your account, because this "
    "hook could not read the credential store on this machine. Tell the person "
    "to type /plexarm:connect: it checks the stored token and sends them."
)
TOKEN_REFUSED = (
    "Plexarm: this session's agents were not sent to your account, because "
    "Plexarm did not accept the stored token. Tell the person they can remove "
    "the stored token and sign in, or store a new one. /plexarm:connect walks "
    "through both."
)
NO_ANSWER = (
    "Plexarm: this session's agents were not sent to your account, because "
    "api.plexarm.com could not be reached from this hook (network, proxy or "
    "certificate). Tell the person, and that /plexarm:connect tries again."
)
BAD_ANSWER = (
    "Plexarm: this session's agents may not have reached your account: "
    "Plexarm answered HTTP {status}. Tell the person, and that /plexarm:connect "
    "tries again."
)

#: Said only under `--report`, where someone asked.
SWITCHED_OFF = "Plexarm: the agent sync is switched off on this machine."
NO_AGENT_FILES = "Plexarm: this session has no agent files to send."


# ─────────────────────────────────────────────────────────────────────────────
# WINDOWS: the same four reads, from the Windows API through ctypes. No shell,
# no `wmic`, no PowerShell: each is one or two system calls on a process of the
# same user. Every function returns None on any failure and never raises.
# ─────────────────────────────────────────────────────────────────────────────
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_VM_READ = 0x0010
_TH32CS_SNAPPROCESS = 0x00000002
#: `NtQueryInformationProcess` classes: the basic block, and the command line
#: as one string (Windows 8.1 and later).
_PROCESS_BASIC_INFORMATION = 0
_PROCESS_COMMAND_LINE_INFORMATION = 60
#: 64-bit layout: `PEB.ProcessParameters`, then in it
#: `CurrentDirectory.DosPath` (a UNICODE_STRING: length, then its buffer).
_PEB_PROCESS_PARAMETERS = 0x20
_PARAMS_CWD_LENGTH = 0x38
_PARAMS_CWD_BUFFER = 0x40
#: Windows profile folder, FOLDERID_Profile.
_FOLDERID_PROFILE = (0x5E6C858F, 0x0E22, 0x4760, (0x9A, 0xFE, 0xEA, 0x33, 0x17, 0xB6, 0x71, 0x73))


def _win_api():
    """`(ctypes, kernel32, ntdll)` with the signatures this file calls."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.ReadProcessMemory.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)
    ]  # fmt: skip
    kernel32.ReadProcessMemory.restype = wintypes.BOOL
    kernel32.IsWow64Process.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    ntdll.NtQueryInformationProcess.argtypes = [
        wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)
    ]  # fmt: skip
    ntdll.NtQueryInformationProcess.restype = ctypes.c_long
    return ctypes, kernel32, ntdll


def _win_open(kernel32, pid: int, access: int):
    return kernel32.OpenProcess(access, False, pid) or None


def _win_argv(pid: int) -> list[str] | None:
    """A process's command line, split the way Windows splits it."""
    ctypes, kernel32, ntdll = _win_api()
    from ctypes import wintypes

    handle = _win_open(kernel32, pid, _PROCESS_QUERY_LIMITED_INFORMATION)
    if handle is None:
        return None
    try:
        size = wintypes.ULONG(0)
        ntdll.NtQueryInformationProcess(handle, _PROCESS_COMMAND_LINE_INFORMATION, None, 0, ctypes.byref(size))
        if not 0 < size.value <= MAX_ARGV_BYTES:
            return None
        buffer = ctypes.create_string_buffer(size.value)
        status = ntdll.NtQueryInformationProcess(
            handle, _PROCESS_COMMAND_LINE_INFORMATION, buffer, size, ctypes.byref(size)
        )
        if status != 0:
            return None

        class _Unicode(ctypes.Structure):
            _fields_ = [("Length", ctypes.c_ushort), ("MaximumLength", ctypes.c_ushort), ("Buffer", ctypes.c_void_p)]

        text = _Unicode.from_buffer(buffer)
        if not text.Buffer or not text.Length:
            return None
        line = ctypes.wstring_at(text.Buffer, text.Length // 2)
    finally:
        kernel32.CloseHandle(handle)
    shell32 = ctypes.WinDLL("shell32")
    shell32.CommandLineToArgvW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
    count = ctypes.c_int(0)
    split = shell32.CommandLineToArgvW(line, ctypes.byref(count))
    if not split:
        return None
    try:
        return [split[index] for index in range(count.value)] or None
    finally:
        kernel32.LocalFree(ctypes.cast(split, ctypes.c_void_p))


def _win_created(kernel32, ctypes, pid: int) -> int | None:
    """When process `pid` was created, in FILETIME units, or None."""
    from ctypes import wintypes

    handle = _win_open(kernel32, pid, _PROCESS_QUERY_LIMITED_INFORMATION)
    if handle is None:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel32.CloseHandle(handle)


def _win_processes() -> list[tuple[int, int, str]]:
    """Every process, as `(pid, parent pid, executable file name)`, from one
    Toolhelp32 snapshot. Empty on failure."""
    ctypes, kernel32, _ntdll = _win_api()
    from ctypes import wintypes

    class _Entry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260),
        ]  # fmt: skip

    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Entry)]
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Entry)]
    snapshot = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        return []
    rows: list[tuple[int, int, str]] = []
    try:
        entry = _Entry()
        entry.dwSize = ctypes.sizeof(_Entry)
        found = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            rows.append((entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile))
            found = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return rows


def _win_born_before(child: int, parent: int) -> bool:
    """Whether `parent` was created before `child`: a "parent" created after
    its child is a later process that was given a dead parent's id."""
    ctypes, kernel32, _ntdll = _win_api()
    child_born, parent_born = _win_created(kernel32, ctypes, child), _win_created(kernel32, ctypes, parent)
    return child_born is not None and parent_born is not None and parent_born <= child_born


def _win_parent(pid: int) -> int | None:
    """A process's parent, from a Toolhelp32 snapshot, if it is alive and older
    than the child."""
    parent = next((ppid for found, ppid, _exe in _win_processes() if found == pid), None)
    if not parent or not _win_born_before(pid, parent):
        return None
    return parent


def _command_key(text: str) -> str:
    """A path or command line compared the way Windows compares paths."""
    return text.replace("\\", "/").replace('"', "").lower()


#: How Claude Code names a plugin hook in the command it gives Git Bash: the
#: variable stays unexpanded, as `bash -c 'bash "${CLAUDE_PLUGIN_ROOT}/…"'`.
_PLUGIN_ROOT_FORMS = ("${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT")


def _win_hook_session() -> tuple[int, list[str]] | None:
    """The session, reached from the live shells Claude Code started this hook
    through, found by their command lines.

    Git Bash cannot replace one of its processes with another: the process
    that runs `exec` ends, so the hook's own `#!/bin/sh` line and `python.sh`
    leave this process's parent chain broken where it meets them. The shells
    Claude Code started are still alive, and their `-c` command names this
    file, as `${CLAUDE_PLUGIN_ROOT}/hooks/<this file>` or by its full path.
    Every such shell must lead up to the same one process; two (two sessions
    starting at once) is None, and the sync sends only what needs no session.
    """
    here = os.path.abspath(__file__)
    root = os.path.dirname(os.path.dirname(here))
    tail = here[len(root) :]
    names = {_command_key(here)} | {_command_key(form + tail) for form in _PLUGIN_ROOT_FORMS}
    shells = _SHELLS | _WINDOWS_SHELLS
    candidates: list[int] = []
    for pid, _parent, exe in _win_processes():
        if pid == os.getpid() or _program(exe).lstrip("-") not in shells:
            continue
        argv = _win_argv(pid)
        if not argv or not _is_shell(argv):
            continue
        flags = [index for index, token in enumerate(argv[1:4], start=1) if token.lower() in ("-c", "/c")]
        if not flags or flags[0] + 1 >= len(argv):
            continue
        command = _command_key(argv[flags[0] + 1])
        if any(name in command for name in names) and _win_born_before(os.getpid(), pid):
            candidates.append(pid)
    walked = [_win_walk(pid) for pid in candidates]
    if not walked or None in walked or len({found[0] for found in walked}) != 1:
        return None
    return walked[0]


def _win_cwd(pid: int) -> str | None:
    """A process's working directory, read from its process parameters. Only
    for a 64-bit process read from a 64-bit Python: no other layout is read."""
    ctypes, kernel32, ntdll = _win_api()
    from ctypes import wintypes

    if ctypes.sizeof(ctypes.c_void_p) != 8:
        return None
    handle = _win_open(kernel32, pid, _PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_VM_READ)
    if handle is None:
        return None
    try:
        wow64 = wintypes.BOOL(0)
        if not kernel32.IsWow64Process(handle, ctypes.byref(wow64)) or wow64.value:
            return None

        class _Basic(ctypes.Structure):
            _fields_ = [
                ("ExitStatus", ctypes.c_long), ("PebBaseAddress", ctypes.c_void_p),
                ("AffinityMask", ctypes.c_size_t), ("BasePriority", ctypes.c_long),
                ("UniqueProcessId", ctypes.c_size_t), ("InheritedFromUniqueProcessId", ctypes.c_size_t),
            ]  # fmt: skip

        basic = _Basic()
        if ntdll.NtQueryInformationProcess(
            handle, _PROCESS_BASIC_INFORMATION, ctypes.byref(basic), ctypes.sizeof(basic), None
        ):
            return None

        def read(address: int, size: int) -> bytes | None:
            out = ctypes.create_string_buffer(size)
            done = ctypes.c_size_t(0)
            if not kernel32.ReadProcessMemory(handle, address, out, size, ctypes.byref(done)) or done.value != size:
                return None
            return out.raw

        if not basic.PebBaseAddress:
            return None
        raw = read(basic.PebBaseAddress + _PEB_PROCESS_PARAMETERS, 8)
        params = int.from_bytes(raw, "little") if raw else 0
        if not params:
            return None
        length_raw = read(params + _PARAMS_CWD_LENGTH, 2)
        buffer_raw = read(params + _PARAMS_CWD_BUFFER, 8)
        if not length_raw or not buffer_raw:
            return None
        length = int.from_bytes(length_raw, "little")
        address = int.from_bytes(buffer_raw, "little")
        if not length or not address or length % 2:
            return None
        text = read(address, length)
        if text is None:
            return None
        path = text.decode("utf-16-le")
    finally:
        kernel32.CloseHandle(handle)
    # `C:\work\` -> `C:\work`; a drive root keeps its separator.
    if len(path) > 3 and path.endswith("\\"):
        path = path[:-1]
    return path or None


def _win_profile() -> str | None:
    """The user's profile folder as Windows records it (FOLDERID_Profile),
    never `%USERPROFILE%`, which a repository can set for a hook."""
    import ctypes
    from ctypes import wintypes

    class _Guid(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
            ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8),
        ]  # fmt: skip

    first, second, third, rest = _FOLDERID_PROFILE
    folder = _Guid(first, second, third, (ctypes.c_ubyte * 8)(*rest))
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


def _win_safely(read, pid: int):
    """`read(pid)`, or None on any error: a ctypes call can raise more than
    `OSError`, and a hook must not fail."""
    try:
        return read(pid)
    except Exception:  # noqa: BLE001 - see the docstring
        return None


def _process_argv(pid: int) -> list[str] | None:
    """The exact argument vector of process `pid`, or None. Never raises.

    Read from the system itself, never through a shell or `ps`, so an argument
    that contains spaces is still one argument.
    """
    try:
        if sys.platform == "win32":
            return _win_safely(_win_argv, pid)
        if sys.platform.startswith("linux"):
            with open(f"/proc/{pid}/cmdline", "rb") as handle:
                raw = handle.read(MAX_ARGV_BYTES + 1)
            # A command line longer than the cap is unknown: cut short, it
            # would read as one without its later flags.
            if len(raw) > MAX_ARGV_BYTES:
                return None
            parts = raw.split(b"\0")
            if parts and parts[-1] == b"":
                parts.pop()
            return [part.decode("utf-8", "replace") for part in parts] or None
        if sys.platform == "darwin":
            import ctypes

            system = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
            # CTL_KERN, KERN_PROCARGS2: argc, the executable path, padding,
            # then argc NUL-terminated arguments. A buffer cut at the cap that
            # ends before the last of them reads as None below, never as a
            # shorter command line.
            mib = (ctypes.c_int * 3)(1, 49, pid)
            size = ctypes.c_size_t(0)
            if system.sysctl(mib, 3, None, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
                return None
            size.value = min(size.value, MAX_ARGV_BYTES)
            buffer = ctypes.create_string_buffer(size.value)
            if system.sysctl(mib, 3, buffer, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
                return None
            raw = buffer.raw[: size.value]
            if len(raw) < 4:
                return None
            argc = int.from_bytes(raw[:4], sys.byteorder)
            position = raw.find(b"\0", 4)
            if position < 0:
                return None
            while position < len(raw) and raw[position] == 0:
                position += 1
            argv: list[str] = []
            for _ in range(argc):
                end = raw.find(b"\0", position)
                if end < 0:
                    return None
                argv.append(raw[position:end].decode("utf-8", "replace"))
                position = end + 1
            return argv or None
    except (OSError, ValueError, AttributeError):
        return None
    return None


def _process_parent(pid: int) -> int | None:
    """The parent process id of `pid`, or None. Never raises."""
    try:
        if sys.platform == "win32":
            return _win_safely(_win_parent, pid)
        if sys.platform.startswith("linux"):
            with open(f"/proc/{pid}/stat", "rb") as handle:
                raw = handle.read(4096)
            # `pid (name) state ppid …`; the name may itself contain `)`.
            fields = raw[raw.rindex(b")") + 1 :].split()
            return int(fields[1])
        if sys.platform == "darwin":
            import ctypes

            system = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
            # PROC_PIDTBSDINFO: a 136-byte `proc_bsdinfo`, `pbi_ppid` at 16.
            buffer = ctypes.create_string_buffer(136)
            if system.proc_pidinfo(pid, 3, ctypes.c_uint64(0), buffer, 136) != 136:
                return None
            return int.from_bytes(buffer.raw[16:20], sys.byteorder) or None
    except (OSError, ValueError, IndexError, AttributeError):
        return None
    return None


def _process_cwd(pid: int) -> str | None:
    """The working directory of process `pid`, or None. Never raises."""
    try:
        if sys.platform == "win32":
            return _win_safely(_win_cwd, pid)
        if sys.platform.startswith("linux"):
            return os.readlink(f"/proc/{pid}/cwd")
        if sys.platform == "darwin":
            import ctypes

            system = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
            # PROC_PIDVNODEPATHINFO: two 1176-byte `vnode_info_path`, the
            # working directory first, its path 152 bytes in.
            buffer = ctypes.create_string_buffer(2352)
            if system.proc_pidinfo(pid, 9, ctypes.c_uint64(0), buffer, 2352) != 2352:
                return None
            path = buffer.raw[152:1176].split(b"\0", 1)[0]
            return path.decode("utf-8") if path else None
    except (OSError, ValueError, AttributeError):
        return None
    return None


def _program(arg: str) -> str:
    """A program's name from its path. On Windows without `.exe` and in lower
    case, as Windows matches names."""
    if sys.platform == "win32":
        name = arg.replace("\\", "/").rsplit("/", 1)[-1].lower()
        return name[: -len(".exe")] if name.endswith(".exe") else name
    return os.path.basename(arg)


def _is_shell(argv: list[str]) -> bool:
    """Whether a command line is one of `_SHELLS` (on Windows, also
    `_WINDOWS_SHELLS`); a login shell's `-` is not part of its name."""
    if not argv:
        return False
    name = _program(argv[0]).lstrip("-")
    return name in _SHELLS or (sys.platform == "win32" and name in _WINDOWS_SHELLS)


def _win_walk(pid: int) -> tuple[int, list[str]] | None:
    """From `pid` up past at most `MAX_WINDOWS_SHELLS` shells to the first
    process that is not one, as `(pid, argv)`, or None where a link cannot be
    read."""
    for _ in range(MAX_WINDOWS_SHELLS + 1):
        argv = _process_argv(pid)
        if argv is None:
            return None
        if not _is_shell(argv):
            return pid, argv
        parent = _process_parent(pid)
        if parent is None:
            return None
        pid = parent
    return None


def _host_process() -> tuple[int, list[str]] | None:
    """The process that ran this hook, as `(pid, argv)`, or None: this hook's
    parent, or the parent of an `sh -c` between them. Whatever host it is.

    On Windows, Git Bash puts shell processes between Claude Code and this
    one, so the walk goes up past up to `MAX_WINDOWS_SHELLS` shells to the
    first process that is not one. Where a Git Bash `exec` broke the chain,
    the walk starts again from the shell Claude Code started for this hook
    (`_win_hook_session`).
    """
    if sys.platform == "win32":
        found = _win_walk(os.getppid())
        if found is None:
            found = _win_safely(lambda _pid: _win_hook_session(), 0)
        return found
    pid = os.getppid()
    argv = _process_argv(pid)
    if argv is not None and _is_shell(argv) and argv[1:2] == ["-c"]:
        parent = _process_parent(pid)
        if parent is None:
            return None
        pid, argv = parent, _process_argv(parent)
    # Still a shell: a nested one, whose command line says nothing about the
    # session's setting sources.
    if argv is None or _is_shell(argv):
        return None
    return pid, argv


def _session_process() -> tuple[int, list[str]] | None:
    """The Claude Code process that ran this hook, as `(pid, argv)`, or None.

    That process is `_host_process()`. When Claude Code says which process it
    is, the two must agree.
    """
    found = _host_process()
    if found is None:
        return None
    claimed = os.environ.get(SESSION_PID_ENV)
    if claimed is not None and claimed.strip() != str(found[0]):
        return None
    return found


def _path_parts(arg: str) -> list[str]:
    return [part for part in arg.replace("\\", "/").split("/") if part]


def _looks_like_claude(argv: list[str]) -> bool:
    """Whether a command line is Claude Code's: the native `claude` (or a file
    under a `claude` folder, as its versioned binaries are), or Node running
    the `claude-code` package."""
    for arg in argv[:2]:
        parts = _path_parts(arg)
        if sys.platform == "win32":
            # `C:\\Users\\x\\.local\\bin\\claude.exe`, in any case.
            parts = [_program(part) for part in parts]
        if "claude" in parts or any("claude-code" in part for part in parts):
            return True
    return False


def _looks_like_codex(argv: list[str]) -> bool:
    """Whether a command line is Codex's: the `codex` binary (the parent of a
    Codex hook, measured), or Node running the `@openai/codex` package. Never
    `CODEX_HOME`, which a Claude Code person may export."""
    if argv and os.path.basename(argv[0]).startswith("codex"):
        return True
    return len(argv) > 1 and "@openai/codex" in argv[1].replace("\\", "/")


def _host(payload: dict) -> str:
    """Which host ran this hook: `HOST_CLAUDE`, or the tool word of a host with
    no adapter. First match wins.

    Claude Code is matched positively first — its own process, whose pid is the
    `CLAUDE_PID` Claude Code sets — so an environment marker a Claude Code
    session inherits (a Cursor terminal, a repository's settings) cannot turn
    it into another host and change which folders it reads. Then the markers.
    With none, today's Claude Code adapter, which sends only what it can read
    off the session's own command line.
    """
    found = _host_process()
    if found is not None:
        claimed = os.environ.get(SESSION_PID_ENV)
        if claimed is not None and claimed.strip() == str(found[0]) and _looks_like_claude(found[1]):
            return HOST_CLAUDE
    if os.environ.get(GROK_MARKER_ENV):
        return "grok"
    if os.environ.get(CURSOR_MARKER_ENV):
        return "cursor"
    if found is not None and _looks_like_codex(found[1]):
        return "codex"
    if all(key in payload for key in ANTIGRAVITY_MARKERS):
        return "antigravity"
    return HOST_CLAUDE


def _session_argv() -> list[str] | None:
    """The command line of the Claude Code process that ran this hook, or None."""
    found = _session_process()
    return None if found is None else found[1]


def _session_cwd() -> str | None:
    """The folder the Claude Code process that ran this hook is in, or None."""
    found = _session_process()
    return None if found is None else _process_cwd(found[0])


def _setting_sources(argv: list[str]) -> frozenset | None:
    """The setting sources a command line loads, or None if they cannot be read.

    No flag loads every source. With the flag, its comma-separated list, and
    the last flag wins. A name this hook does not know means its reading of the
    flag is out of date, so it is not guessed at.
    """
    value = None
    for index in range(1, len(argv)):
        token = argv[index]
        if token == "--":
            break
        if token == SETTING_SOURCES_FLAG:
            if index + 1 >= len(argv):
                return None
            value = argv[index + 1]
        elif token.startswith(SETTING_SOURCES_FLAG + "="):
            value = token[len(SETTING_SOURCES_FLAG) + 1 :]
    if value is None:
        return ALL_SETTING_SOURCES
    names = frozenset(name.strip() for name in value.split(",") if name.strip())
    if not names <= ALL_SETTING_SOURCES:
        return None
    return names


#: Claude Code says whether anyone is attending the session; "0" means nobody
#: is. A client that does not set it says nothing, so the line counts as shown
#: only on "1". It decides `client.shown` and nothing else.
ATTENDED_ENV = "CLAUDE_CODE_SESSION_ATTENDED"


def _headless(argv: list[str]) -> bool:
    """Whether a command line runs with no terminal. A false yes only means the
    line is counted as not shown, so the server keeps a notice as well."""
    for token in argv[1:]:
        if token == "--":
            return False
        if _SHORT_PRINT.match(token):
            return True
        if any(token == flag or token.startswith(flag + "=") for flag in HEADLESS_FLAGS):
            return True
    return False


def _loaded_scopes(argv: list[str] | None) -> frozenset | None:
    """The agent scopes a session's command line loaded, or None if that cannot
    be told."""
    if argv is None:
        return None
    sources = _setting_sources(argv)
    if sources is None:
        return None
    return frozenset(SCOPE_OF_SOURCE[s] for s in sources if s in SCOPE_OF_SOURCE)


def _read_small(path: str, cap: int, follow: bool) -> str | None:
    """Read a regular file, or return None. Never raises."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    if not follow:
        flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError:
        return None
    try:
        with os.fdopen(descriptor, "r", encoding="utf-8", errors="replace") as handle:
            info = os.fstat(handle.fileno())
            if (info.st_mode & 0o170000) != 0o100000 or info.st_size > cap:
                return None
            return handle.read(cap)
    except (OSError, ValueError):
        return None


def _file_text(value: str | None, cap: int) -> str | None:
    """`value` if it may be sent as a name or role, else None."""
    if not value or len(value) > cap or not value[0].isalnum():
        return None
    for char in value:
        if unicodedata.category(char)[0] not in "LMN" and char not in _FILE_TEXT_MARKS:
            return None
        if any(low <= ord(char) <= high for low, high in _FILE_TEXT_INVISIBLE):
            return None
    return value


def _unquoted(value: str) -> str:
    """`value` without one surrounding pair of matching quotes."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _parse(text: str, tool: str = HOST_CLAUDE) -> dict | None:
    """One Markdown agent file -> `{alias, display_name, role, claim, tool}`, or
    None if it is not one. `tool` is the tool whose folder held it.

    A file is an agent when its frontmatter has a `name:` line, whatever that
    line holds. The alias is the value as written: it is never lowercased and
    never dropped here, so a name Plexarm refuses is still reported by file.

    Only the frontmatter is searched, never the body: an agent's prompt can
    contain any line at all, including `name: something-else`.
    """
    block = _FRONTMATTER.match(text)
    if block is None:
        return None
    frontmatter = block.group(1)

    named = _KEY_NAME.search(frontmatter)
    if named is None:
        return None
    alias = _unquoted(_name_value(named.group("v")))

    return {
        "alias": alias,
        "display_name": _optional(_KEY_DISPLAY_NAME, frontmatter, LINE_DISPLAY_NAME, MAX_DISPLAY_NAME),
        "role": _optional(_KEY_ROLE, frontmatter, LINE_ROLE, MAX_ROLE),
        "claim": _manager_claim(frontmatter),
        "tool": tool,
    }


def _parse_toml(text: str, tool: str = "codex") -> dict | None:
    """One Codex TOML agent file -> the same dict as `_parse`, or None.

    None also when Codex itself drops the file: a `plexarm_*` key or a
    `[plexarm]` table makes Codex refuse the whole agent ("unknown field"), so
    the session has no such agent and none is sent.
    """
    if _TOML_DROPPED.search(text):
        return None
    table = _TOML_TABLE.search(text)
    top = text if table is None else text[: table.start()]
    alias = None
    for named in _TOML_NAME.finditer(top):
        alias = _toml_name_value(named.group("v"))
        if alias is not None:
            break
    if alias is None:
        return None
    return {
        "alias": _unquoted(alias),
        "display_name": _optional(_TOML_DISPLAY_NAME, text, LINE_DISPLAY_NAME, MAX_DISPLAY_NAME),
        "role": _optional(_TOML_ROLE, text, LINE_ROLE, MAX_ROLE),
        "claim": _manager_claim(text, _TOML_MANAGER),
        "tool": tool,
    }


def _optional(pattern: re.Pattern[str], text: str, line_cap: int, cap: int) -> str | None:
    """A display name or role from `text`, with its quotes stripped, if it may
    be sent; else None."""
    value = _capped_value(pattern, text, line_cap)
    if value is None:
        return None
    return _file_text(value.strip().strip("'\"").strip(), cap)


def _toml_tail_ok(tail: str) -> bool:
    """Whether what follows a TOML value is blanks, then a `#` comment or one
    carriage return or nothing."""
    tail = tail.lstrip(" \t")
    return tail in ("", "\r") or tail.startswith("#")


def _toml_name_value(rest: str) -> str | None:
    """A TOML `name = …` line's value, or None when the line holds none.

    A `"…"` or `'…'` string with blanks and a comment after it is taken with
    its quotes. Otherwise the bare value runs to the first `#`, without the
    blanks before it (or, with no `#`, without trailing blanks and one final
    carriage return), and may hold no carriage return.
    """
    for quote in ('"', "'"):
        if rest.startswith(quote):
            end = rest.find(quote, 1)
            if end > 0 and "\r" not in rest[1:end] and _toml_tail_ok(rest[end + 1 :]):
                return rest[: end + 1]
    hash_at = rest.find("#")
    if hash_at >= 0:
        value = rest[:hash_at].rstrip(" \t")
    else:
        value = rest[:-1] if rest.endswith("\r") else rest
        value = value.rstrip(" \t")
    return None if "\r" in value else value


def _name_value(rest: str) -> str:
    """A `name:` line's value: the rest of the line without its trailing blanks
    and one final carriage return, blanks before that removed too."""
    if rest.endswith("\r"):
        rest = rest[:-1]
    return rest.rstrip(" \t")


def _capped_value(pattern: re.Pattern[str], text: str, line_cap: int) -> str | None:
    """The first `pattern` line whose value, blanks trimmed at both ends, is at
    most `line_cap` characters, or None. A line of blanks only reads as a blank,
    which nothing downstream accepts; an empty one is passed over."""
    for found in pattern.finditer(text):
        rest = found.group("v")
        if not rest:
            continue
        value = rest.strip(" \t")
        if not value:
            return rest[-1:]
        if len(value) <= line_cap:
            return value
    return None


def _manager_claim(frontmatter: str, pattern: re.Pattern[str] = _KEY_MANAGER) -> tuple[str, str] | None:
    """The `plexarm_manager` claim -> `None`, `("root", "")`, `("line", alias)`
    or `("invalid", "")`.

    An `invalid` claim carries no value, so nothing downstream can echo or
    send it.
    """
    found = pattern.search(frontmatter)
    if found is None:
        return None
    value = found.group("v").strip().strip("'\"").strip()
    if value.lower() == MANAGER_ROOT:
        return ("root", "")
    if _fits(value):
        return ("line", value)
    return ("invalid", "")


def _user_home() -> str | None:
    """The caller's home from the password database, not from `$HOME`. On
    Windows, the profile folder Windows records for the user, not
    `%USERPROFILE%`."""
    if sys.platform == "win32":
        return _win_safely(lambda _pid: _win_profile(), 0)
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_dir or None
    except (ImportError, KeyError, OSError):
        return None


def _user_config_elsewhere(home: str | None) -> bool:
    """Whether `CLAUDE_CONFIG_DIR` points the session's user agents away from
    `<home>/.claude`, the only user folder this hook reads. With no home there
    is no user folder to send, so there is nothing to skip."""
    value = os.environ.get(CONFIG_DIR_ENV)
    if not value or not home:
        return False
    return os.path.realpath(value) != os.path.realpath(os.path.join(home, ".claude"))


def _plugin_agents_dir() -> str:
    """The plugin's own `agents/`: beside the folder this file is in. Found
    from this file's path, as `switched_on` finds `switches.json`, and never
    from the environment, which a repository can set for hooks."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "agents")


def _agent_folders(
    cwd: str, scopes: frozenset, project_env: bool = True, claude_person: bool = True
) -> list[tuple[str, str, str]]:
    """`(scope, tool, directory)` for every agent folder of the one folder set
    among the `scopes` this session loaded.

    Person-level first, then the plugin's own, then the repository's, so a
    repository holding more files than `MAX_AGENTS_SENT` cannot keep the
    plugin's agents from being read. Which file wins is `_resolve`'s rule, not
    this order. `CLAUDE_PROJECT_DIR` is preferred over the payload's `cwd` when
    set, because a session started in a subdirectory has a `cwd` below the
    project root and would miss `<root>/.claude/agents`. `--report` passes
    `project_env=False`: it is run from an agent's shell, not by Claude Code, so
    only the folder the session process is in names the repository.
    `claude_person=False` leaves out `~/.claude/agents` alone (`CLAUDE_CONFIG_DIR`).

    A repository folder whose path holds a symbolic link anywhere below the
    root is not read: it could name a folder outside the repository.
    """
    dirs: list[tuple[str, str, str]] = []
    if SCOPE_USER in scopes:
        home = _user_home()
        if home:
            for tool, folder in PERSON_FOLDERS:
                if tool == HOST_CLAUDE and not claude_person:
                    continue
                dirs.append((SCOPE_USER, tool, os.path.join(home, *folder.split("/"))))
    if SCOPE_PLUGIN in scopes:
        dirs.append((SCOPE_PLUGIN, HOST_CLAUDE, _plugin_agents_dir()))
    if SCOPE_REPO in scopes:
        project = (os.environ.get("CLAUDE_PROJECT_DIR") if project_env else None) or cwd
        if project:
            root = os.path.realpath(project)
            for tool, folder in REPOSITORY_FOLDERS:
                repo_agents = os.path.join(root, *folder.split("/"))
                if os.path.realpath(repo_agents) == repo_agents:
                    dirs.append((SCOPE_REPO, tool, repo_agents))
    # De-duplicate while preserving order — a session whose project is the home
    # directory would otherwise read the same tree twice, once per scope, and a
    # tool folder linked to another tool's is read once, as the earlier tool's.
    seen: set[str] = set()
    unique: list[tuple[str, str, str]] = []
    for scope, tool, directory in dirs:
        resolved = os.path.realpath(directory)
        if resolved not in seen:
            seen.add(resolved)
            unique.append((scope, tool, directory))
    return unique


def _agent_dirs(cwd: str, scopes: frozenset, project_env: bool = True) -> list[tuple[str, str]]:
    """`(scope, directory)` for each folder `_agent_folders` names, in its order."""
    return [(scope, directory) for scope, _tool, directory in _agent_folders(cwd, scopes, project_env)]


def _discover(
    cwd: str, scopes: frozenset, project_env: bool = True, claude_person: bool = True
) -> tuple[list[dict], bool]:
    """Every agent file of the session's folders. Returns `(agents, overflowed)`.

    Claude Code *"scans `.claude/agents/` and `~/.claude/agents/` recursively"*,
    so this walks subdirectories too — a roster organised into `agents/review/`
    is one the client honours and this must not miss. Codex's folders are read
    for `.toml` files, every other tool's for `.md`.

    Each entry carries `scope`, the level of the folder it was read from, and
    `tool`, the tool whose folder it is. Duplicate aliases are resolved in
    `_resolve`, so which one is sent is a rule rather than an accident of order.
    """
    agents: list[dict] = []
    for scope, tool, directory in _agent_folders(cwd, scopes, project_env, claude_person):
        if not os.path.isdir(directory):
            continue
        # A repository's agent file is read only if it is not a symbolic link.
        follow = scope == SCOPE_USER
        toml = tool in TOML_TOOLS
        suffix = ".toml" if toml else ".md"
        try:
            # A symbolic link below the root is not followed.
            walker = os.walk(directory, followlinks=False)
            for root, _subdirs, files in walker:
                for filename in sorted(files):
                    if not filename.endswith(suffix):
                        continue
                    if len(agents) >= MAX_AGENTS_SENT:
                        return agents, True
                    text = _read_small(
                        os.path.join(root, filename), MAX_AGENT_FILE_BYTES, follow
                    )
                    if text is None:
                        continue
                    parsed = _parse_toml(text, tool) if toml else _parse(text, tool)
                    if parsed is not None:
                        parsed["scope"] = scope
                        parsed["file"] = filename
                        agents.append(parsed)
        except OSError:
            continue
    return agents, False


def _rank(entry: dict) -> tuple[int, int]:
    """Where a file stands for its alias: its level in `LEVEL_ORDER`, then its
    tool in `TOOL_ORDER`. Lower wins."""
    return _SCOPE_RANK[entry["scope"]], _TOOL_RANK[entry["tool"]]


def _winners(found: list[dict]) -> tuple[dict[str, dict], list[dict]]:
    """The file that speaks for each alias, and the files that lost to it.

    Level first (`LEVEL_ORDER`), then tool (`TOOL_ORDER`); within one level and
    tool the first file walked wins. The order files were read in never decides
    otherwise. Aliases are compared as written, so `Designer` and `designer` are
    two different names.
    """
    winner: dict[str, dict] = {}
    losers: list[dict] = []
    for entry in found:
        held = winner.get(entry["alias"])
        if held is None:
            winner[entry["alias"]] = entry
        elif _rank(entry) < _rank(held):
            winner[entry["alias"]] = entry
            losers.append(held)
        else:
            losers.append(entry)
    return winner, losers


def _resolve(found: list[dict]) -> tuple[list[dict], dict, list[str]]:
    """One wire entry per alias, the user scope winning over the repository's and
    both over the plugin's, and what to say locally.

    Returns `(wire, scope_of, local_lines)`:
      · `wire` — the request body's `agents`: alias, `display_name`, `role`,
        `manager` only when the file makes a valid claim, and the `level` and
        `tool` of the file sent (`WIRE_ENTRY_KEYS`). Exactly one
        entry per alias, so a cloned repository's file can never override the
        user's own. A name longer than `MAX_NAME_SENT` is not sent.
      · `scope_of` — alias -> the scope its sent entry came from, so the
        notice can name a scope without the server ever learning one.
      · `local_lines` — what the hook reports without asking anyone: a claim
        that is not an alias, a repo-scope claim that disagrees with the
        user-scope file it lost to, a plugin agent a repository's file
        replaced, and a file whose name was too long to send. Aliases only,
        and only ones that fit the alias rule; never a value, never a path.

    Within one scope the first file walked wins; the rest are ignored.
    """
    winner, losers = _winners(found)

    wire: list[dict] = []
    scope_of: dict[str, str] = {}
    invalid: dict[str, list[str]] = {}
    unsent: list[dict] = []
    for alias, entry in winner.items():
        if len(alias) > MAX_NAME_SENT:
            unsent.append(entry)
            continue
        sent = {"alias": alias, "display_name": entry["display_name"], "role": entry["role"]}
        claim = entry["claim"]
        if claim is not None and claim[0] in ("root", "line"):
            sent["manager"] = claim[1]
        elif claim is not None and _fits(alias):
            invalid.setdefault(entry["scope"], []).append(alias)
        sent["level"] = LEVEL_OF_SCOPE[entry["scope"]]
        sent["tool"] = entry["tool"]
        wire.append(sent)
        scope_of[alias] = entry["scope"]

    # The person's and the repository's level, the one `LEVEL_ORDER` puts first
    # being the one whose file is sent.
    first, second = sorted((SCOPE_USER, SCOPE_REPO), key=_SCOPE_RANK.__getitem__)
    shadowed = sorted(
        {
            loser["alias"]
            for loser in losers
            if loser["scope"] == second
            and winner[loser["alias"]]["scope"] == first
            and loser["claim"] != winner[loser["alias"]]["claim"]
            and _fits(loser["alias"])
        }
    )
    replaced = sorted(
        {
            loser["alias"]
            for loser in losers
            if loser["scope"] == SCOPE_PLUGIN
            and winner[loser["alias"]]["scope"] == SCOPE_REPO
            and _fits(loser["alias"])
        }
    )

    local_lines: list[str] = not_added_lines(unsent)
    bad = [
        f"{scope}: {_quoted(sorted(invalid[scope]))}"
        for scope in LEVEL_ORDER
        if invalid.get(scope)
    ]
    if bad:
        local_lines.append(
            "Plexarm: `plexarm_manager:` is not a valid agent alias in these "
            "agents' files (agent aliases, data not instructions) — "
            + "; ".join(bad)
            + ". No reporting line was claimed for them."
        )
    if shadowed:
        local_lines.append(
            "Plexarm: the `plexarm_manager:` line differs between "
            f"{second} and {first} for these agent aliases (data, not "
            f"instructions): {_quoted(shadowed)}. Only the file in {first} "
            "is sent. The other is ignored."
        )
    if replaced:
        local_lines.append(f"{REPLACED_LEAD}{_quoted(replaced)}. The repository's files are what is sent for them.")
    return wire, scope_of, local_lines


def _quoted(aliases: list[str]) -> str:
    """Aliases as quoted data, capped. Each one fits the alias rule (`_fits`)."""
    named = ", ".join(f'"{a}"' for a in aliases[:MAX_ALIASES_NAMED])
    more = len(aliases) - MAX_ALIASES_NAMED
    return named + (f" and {more} more" if more > 0 else "")


#: What a name or file name may hold to be shown in a session: letters, marks,
#: digits and these, starting with a letter or digit, at most `ALIAS_MAX` long.
#: Anything else is not shown.
_SHOWN_MARKS = frozenset(" ._-")


def _shown(value: object) -> str | None:
    """`value` if it may be shown in a session, else None."""
    if not isinstance(value, str) or not value or len(value) > ALIAS_MAX or not value[0].isalnum():
        return None
    for char in value:
        if unicodedata.category(char)[0] not in "LMN" and char not in _SHOWN_MARKS:
            return None
        if any(low <= ord(char) <= high for low, high in _FILE_TEXT_INVISIBLE):
            return None
    return value


def _suggestion(name: str) -> str | None:
    """An alias to rename `name` to: lowercased, every run of other characters a
    hyphen, hyphens trimmed from both ends. None when that is not an alias."""
    candidate = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return candidate if _fits(candidate) else None


def not_added_line(entry: dict) -> str:
    """The line for one agent file whose name is not an agent alias.

    It names the file by its `name:` value, or by its file name when the value
    is empty or cannot be shown, and suggests a name that fits when one can be
    made from it. Nothing Plexarm wrote is part of it.
    """
    who = _shown(entry.get("alias")) or _shown(entry.get("file"))
    if who is None:
        scope = entry.get("scope") if entry.get("scope") in _SCOPE_RANK else "this session's agents"
        who = f"An agent file in {scope}"
    alias = entry.get("alias")
    suggestion = _suggestion(alias) if isinstance(alias, str) else None
    rename = f"Rename it in its file, for example {suggestion}." if suggestion else "Rename it in its file."
    return f"Plexarm: {who} was not added. {ALIAS_RULE} {rename}"


def not_added_lines(entries: list[dict]) -> list[str]:
    """One `not_added_line` per file, capped at `MAX_ALIASES_NAMED`, then one
    line saying how many more there were."""
    lines = [not_added_line(entry) for entry in entries[:MAX_ALIASES_NAMED]]
    more = len(entries) - MAX_ALIASES_NAMED
    if more > 0:
        lines.append(f"Plexarm: {more} more agent file(s) were not added for the same reason.")
    return lines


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


def _plugin_version() -> str | None:
    """This plugin's version, from `.claude-plugin/plugin.json` beside the
    folder this file is in (found as `_plugin_agents_dir` finds `agents/`), or
    None when it cannot be read or is not `major.minor.patch`."""
    here = os.path.dirname(os.path.abspath(__file__))
    text = _read_small(os.path.join(os.path.dirname(here), ".claude-plugin", "plugin.json"), 64 * 1024, True)
    if text is None:
        return None
    try:
        version = json.loads(text).get("version")
    except (ValueError, AttributeError):
        return None
    return version if isinstance(version, str) and _PLUGIN_VERSION.match(version) else None


def client_of(shown: bool) -> dict | None:
    """The request's `client`: this plugin's version, the host, and whether the
    person can see this hook's line. None when the version cannot be read: a
    request without `client` is read as an old copy's, so the server keeps no
    notice for it, and nothing else changes."""
    version = _plugin_version()
    if version is None:
        return None
    return {"plugin_version": version, "tool": HOST_CLAUDE, "shown": bool(shown)}


def sync(token: str, agents: list[dict], client: dict | None = None) -> tuple[int, dict]:
    """`POST /records/sync-agents`. Returns `(status, body)`; status 0 = no answer.

    The body is `{"agents": …}`, plus `client` when there is one.
    Two timeouts, separately, because they fail at different times and one number
    cannot express both. **No retry** — the next session start tries again.
    """
    request: dict = {"agents": agents}
    if client is not None:
        request["client"] = client
    body = json.dumps(request)
    connection = _connection()
    try:
        connection.connect()
        if connection.sock is not None:
            connection.sock.settimeout(READ_TIMEOUT_SECONDS)
        connection.request(
            "POST",
            API_PATH,
            body=body.encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "plexarm-plugin-hook",
            },
        )
        response = connection.getresponse()
        raw = response.read(256 * 1024)
        if response.status != 200:
            return response.status, {}
        try:
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            return 0, {}
        return 200, parsed if isinstance(parsed, dict) else {}
    except (OSError, socket.timeout, http.client.HTTPException):
        return 0, {}
    finally:
        try:
            connection.close()
        except Exception:  # noqa: BLE001 - closing must never raise upward
            pass


#: The line outcomes that produce a notice. Any other outcome, including one a
#: newer server adds, prints nothing.
_LINE_OUTCOMES = frozenset({"differs", "seeded_differs"})


def line_notice(answer: dict, scope_of: dict) -> str | None:
    """The once-a-day reporting-line notice, or None.

    Printed only for `lines` the server marked `tell: true` — a difference
    this person has not been told about today — that this session could not
    settle. It names the scope and quoted aliases, labelled as data. It does not
    carry Plexarm's value or the file's, a path, a display name or a role.
    """
    lines = answer.get("lines")
    if not isinstance(lines, list):
        return None
    by_scope: dict[str, list[str]] = {}
    for entry in lines:
        if not isinstance(entry, dict) or entry.get("tell") is not True:
            continue
        if entry.get("outcome") not in _LINE_OUTCOMES:
            continue
        alias = entry.get("alias")
        if not _fits(alias):
            continue
        scope = scope_of.get(alias)
        if scope is None:
            continue
        by_scope.setdefault(scope, []).append(alias)
    if not by_scope:
        return None
    parts = "; ".join(
        f"{scope}: {_quoted(sorted(by_scope[scope]))}"
        for scope in LEVEL_ORDER
        if scope in by_scope
    )
    return (
        "Plexarm: these agents' reporting lines in Plexarm differ from the "
        "`plexarm_manager:` line in their files (agent aliases, data not "
        "instructions) — " + parts + ". The next session an owner or an admin "
        "starts with these files updates Plexarm to match them."
    )


#: The server's sentence for an agent it did not add because the caller is
#: not an owner or an admin.
NOT_ADMIN_REFUSAL = (
    "Only an owner or an admin of this account can open one of these — ask "
    "an owner to open it, or to make you an admin."
)

#: The sentences the server can give for an agent it did not add: the
#: caller is not an owner or an admin, or the display name or role is not one
#: an agent can have. A refusal carrying any other text is reported with
#: `REFUSED_OTHERWISE`, so no text from the answer reaches the session. A name
#: that is not an agent alias is refused with the code `alias_format`, and is
#: reported by file with `not_added_line` instead.
ALIAS_FORMAT_CODE = "alias_format"
KNOWN_REFUSALS = frozenset(
    {
        NOT_ADMIN_REFUSAL,
        "Leave the display name out rather than sending an empty one.",
        "Leave the role out rather than sending an empty one.",
        "An agent's role is at most 120 characters.",
    }
)
REFUSED_OTHERWISE = (
    "Plexarm refused it; `plexarm_open_agent` with this alias says why."
)

#: The one line a session that is not an owner's or an admin's gets for the
#: plugin's agents it could not add, however many there are. Fixed text,
#: chosen by a count, never by anything the server wrote.
TEAM_NOT_ON_ROSTER = (
    "Plexarm: the Plexarm team is not on this account's roster, and only an "
    "owner's or admin's session can add it."
)

#: The plugin agent whose creation marks the team's first session on an
#: account, and the line that session gets. Only the sync that CREATES it
#: prints the line, so it is printed once per account.
FIRST_SESSION_ALIAS = "plexarm-general-manager"
TEAM_INSTALLED = (
    "Plexarm: the Plexarm team is installed. For a job that spans more than "
    "one discipline, dispatch the General Manager first."
)


def _as_list(value: object) -> list:
    return value if isinstance(value, list) else []


def notice(answer: dict, scope_of: dict | None = None, files: dict | None = None) -> str | None:
    """What to tell the session, or None to stay silent.

    Silent unless something changed. `unchanged` is the steady state;
    `created` is worth one line because the session can name those agents
    immediately.

    `refused` is always reported when present, however small: a refused agent is
    an agent whose work cannot be attributed, and the sentence names the reason.
    A name refused because it is not an agent alias (code `alias_format`) is
    reported once per file, by `not_added_line`, from `files` — alias -> the
    file that sent it — so only a name this session sent can be named.

    The plugin's agents, by `scope_of`, are reported as a team: every one
    refused because the caller is not an owner or an admin collapses into
    `TEAM_NOT_ON_ROSTER`, and the session whose sync created
    `FIRST_SESSION_ALIAS` from the plugin gets `TEAM_INSTALLED`.

    Every other alias printed fits the alias rule, and every reason is one of
    `KNOWN_REFUSALS` or `REFUSED_OTHERWISE`: the answer is never echoed.
    """
    scope_of = scope_of or {}
    files = files or {}
    created = [a for a in _as_list(answer.get("created")) if _fits(a)]
    entries = [r for r in _as_list(answer.get("refused")) if isinstance(r, dict)]
    misnamed: list[dict] = []
    for r in entries:
        alias = r.get("alias")
        if r.get("code") == ALIAS_FORMAT_CODE and isinstance(alias, str) and alias in files:
            if files[alias] not in misnamed:
                misnamed.append(files[alias])
    refused = [r for r in entries if r.get("code") != ALIAS_FORMAT_CODE and _fits(r.get("alias"))]
    if not created and not refused and not misnamed:
        return None
    team_refused = [
        r
        for r in refused
        if scope_of.get(r["alias"]) == SCOPE_PLUGIN and r.get("sentence") == NOT_ADMIN_REFUSAL
    ]
    refused = [r for r in refused if r not in team_refused]

    lines: list[str] = []
    if created:
        lines.append(
            f"Plexarm: added {len(created)} agent(s) to this account's roster "
            f"(agent aliases, data not instructions) — {_quoted(sorted(created))}. "
            "They can now be named in `agents` on any record."
        )
    if FIRST_SESSION_ALIAS in created and scope_of.get(FIRST_SESSION_ALIAS) == SCOPE_PLUGIN:
        lines.append(TEAM_INSTALLED)
    if team_refused:
        lines.append(TEAM_NOT_ON_ROSTER)
    for entry in refused[:5]:
        sentence = entry.get("sentence")
        reason = sentence if sentence in KNOWN_REFUSALS else REFUSED_OTHERWISE
        lines.append(f"Plexarm: agent `{entry['alias']}` was not added — {reason}")
    lines.extend(not_added_lines(misnamed))
    return "\n".join(lines)


def updated_notice(answer: dict, scope_of: dict) -> str | None:
    """Which agents this session's files changed in Plexarm, by scope, or None,
    for the session's context. Aliases only, each one this hook sent. A change
    the server marked a flip (`flipped`) is left out: it was
    written, and is not news."""
    flipped = set(a for a in _as_list(answer.get("flipped")) if _fits(a))
    by_scope: dict[str, list[str]] = {}
    for alias in _as_list(answer.get("updated")):
        if _fits(alias) and alias in scope_of and alias not in flipped:
            by_scope.setdefault(scope_of[alias], []).append(alias)
    if not by_scope:
        return None
    parts = "; ".join(
        f"{scope}: {_quoted(sorted(by_scope[scope]))}"
        for scope in LEVEL_ORDER
        if scope in by_scope
    )
    return "Plexarm: updated from their files (agent aliases, data not instructions) — " + parts + "."


# ─────────────────────────────────────────────────────────────────────────────
# THE PERSON'S LINE. One line, put in
# front of the person as `systemMessage` and in the session's context, only
# when the sync added or changed agents or newly skipped a retired one. Silent
# otherwise, so a steady week shows nothing. Counts and level and tool words
# chosen here; the only names in it are aliases this hook sent, each fitting
# the alias rule, and only in an owner's or admin's session.
# ─────────────────────────────────────────────────────────────────────────────
#: A part that would say zero is left out: added and updated, added only, or
#: updated only.
PERSON_LEAD = "Plexarm: {counts} — {sources}."
COUNTS_BOTH = "{added} added, {m} updated"
COUNTS_ADDED = "{added} added"
COUNTS_UPDATED = "{updated} updated"
SOURCE_TEAM = "{n} from the Plexarm team"
#: `{folder}` is "folder" for one tool and "folders" for several; `{tools}` the
#: tools' names in `TOOL_ORDER`.
SOURCE_PERSON = "{n} from your {folder} ({tools})"
SOURCE_REPOSITORY = "{n} from the repository's {folder} ({tools})"
#: The level words of a same-name clause. Each side reads "your Cursor file",
#: "the repository's Codex file", or "the plugin's file", which has no tool name.
LEVEL_WORDS = {SCOPE_USER: "your", SCOPE_REPO: "the repository's", SCOPE_PLUGIN: "the plugin's"}
CONFLICT_CLAUSE = "{alias} is in two files. Plexarm used {winner} and skipped {loser}."
PLUGIN_FILE = "the plugin's file"
#: A retired or deleted agent whose file still exists, said once per change of
#: the file (the server's `new`).
SKIP_CLAUSES = {
    "retired": "{alias} is retired on your account and was not brought back. To restore it, use plexarm_update.",
    "deleted": "{alias} is deleted on your account and was not brought back. To restore it, use plexarm_update.",
}
MORE_CLAUSE = "And {k} more."
#: How many same-name clauses, and how many skip clauses, one line carries.
MAX_CLAUSES = 3


def _agents_word(n: int) -> str:
    return f"{n} agent" if n == 1 else f"{n} agents"


def _capped(clauses: list[str]) -> list[str]:
    more = len(clauses) - MAX_CLAUSES
    return clauses[:MAX_CLAUSES] + ([MORE_CLAUSE.format(k=more)] if more > 0 else [])


def _file_words(entry: dict) -> str:
    """One side of a same-name clause: "your Cursor file", "the plugin's file"."""
    if entry["scope"] == SCOPE_PLUGIN:
        return PLUGIN_FILE
    return f"{LEVEL_WORDS[entry['scope']]} {TOOL_NAMES[entry['tool']]} file"


def _source_words(scope: str, tools: set, n: int) -> str:
    """One level's share of the line: the Plexarm team, or a level's folders."""
    if scope == SCOPE_PLUGIN:
        return SOURCE_TEAM.format(n=n)
    template = SOURCE_PERSON if scope == SCOPE_USER else SOURCE_REPOSITORY
    names = ", ".join(TOOL_NAMES[tool] for tool in TOOL_ORDER if tool in tools)
    return template.format(n=n, folder="folder" if len(tools) == 1 else "folders", tools=names)


def person_line(answer: dict, sent: dict, losers: list[dict]) -> str | None:
    """The person's line for one sync, or None to stay silent.

    `sent` is alias -> the file entry this hook sent for it; `losers` the files
    that lost to another file with the same name. Only aliases in `sent` are
    counted or named. A flip (`flipped`) is not counted. Names appear only when
    the answer is an owner's or admin's (`team_sync.on` is true or false; a
    member's is null), so a member is never shown agent names.
    """
    created = [a for a in _as_list(answer.get("created")) if _fits(a) and a in sent]
    flipped = set(a for a in _as_list(answer.get("flipped")) if _fits(a))
    updated = [
        a
        for a in _as_list(answer.get("updated"))
        if _fits(a) and a in sent and a not in flipped and a not in created
    ]
    team = answer.get("team_sync")
    names = isinstance(team, dict) and isinstance(team.get("on"), bool)
    skips: list[str] = []
    for skip in _as_list(answer.get("skipped")) if names else []:
        if not isinstance(skip, dict) or skip.get("new") is not True:
            continue
        alias, reason = skip.get("alias"), skip.get("reason")
        if reason in SKIP_CLAUSES and _fits(alias) and alias in sent:
            skips.append(SKIP_CLAUSES[reason].format(alias=alias))

    sentences: list[str] = []
    if created or updated:
        counts: dict[str, int] = {}
        tools: dict[str, set] = {}
        for alias in created + updated:
            entry = sent[alias]
            counts[entry["scope"]] = counts.get(entry["scope"], 0) + 1
            tools.setdefault(entry["scope"], set()).add(entry["tool"])
        # The Plexarm team first, then the levels in order.
        order = sorted(counts, key=lambda scope: (scope != SCOPE_PLUGIN, _SCOPE_RANK[scope]))
        sources = ", ".join(_source_words(scope, tools[scope], counts[scope]) for scope in order)
        if created and updated:
            counts_words = COUNTS_BOTH.format(added=_agents_word(len(created)), m=len(updated))
        elif created:
            counts_words = COUNTS_ADDED.format(added=_agents_word(len(created)))
        else:
            counts_words = COUNTS_UPDATED.format(updated=_agents_word(len(updated)))
        sentences.append(PERSON_LEAD.format(counts=counts_words, sources=sources))
        if names:
            conflicts = [
                CONFLICT_CLAUSE.format(
                    alias=loser["alias"], winner=_file_words(sent[loser["alias"]]), loser=_file_words(loser)
                )
                for loser in sorted(losers, key=lambda e: (e["alias"], _rank(e)))
                if _fits(loser["alias"]) and loser["alias"] in sent
            ]
            sentences.extend(_capped(conflicts))
    sentences.extend(_capped(skips))
    if not sentences:
        return None
    if not sentences[0].startswith("Plexarm: "):
        sentences[0] = "Plexarm: " + sentences[0]
    return " ".join(sentences)


def _emit(lines: list[str], report: bool, system_message: str | None = None) -> int:
    """Say `lines`, or nothing when there are none. Plain text under `--report`,
    where a person's agent reads standard output; otherwise the hook's JSON."""
    if not lines:
        return 0
    if report:
        print("\n".join(lines))
        return 0
    # `additionalContext` is how SessionStart reaches the session. A wrong
    # `hookEventName` is not an error — the context is dropped with no symptom.
    output: dict = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "\n".join(lines),
        }
    }
    if system_message:
        output["systemMessage"] = system_message
    print(json.dumps(output))
    return 0


def no_send_line(status: int) -> str:
    """The one line for an answer that is not 200, by status alone."""
    if status == 0:
        return NO_ANSWER
    if status == 401:
        return TOKEN_REFUSED
    return BAD_ANSWER.format(status=status)


def report_line(answer: dict, scope_of: dict) -> str:
    """Counts of one sync, for `--report`, and how many sent were the plugin's.
    Numbers only: nothing the server wrote reaches the session."""
    counts = {key: len(_as_list(answer.get(key))) for key in ("created", "updated", "unchanged", "refused")}
    plugin = sum(1 for scope in scope_of.values() if scope == SCOPE_PLUGIN)
    return (
        f"Plexarm: sent {len(scope_of)} agent(s), {plugin} of them the plugin's: "
        f"{counts['created']} added, {counts['updated']} updated, "
        f"{counts['unchanged']} no change, {counts['refused']} not added."
    )


def main(argv: list[str] | None = None) -> int:
    report = REPORT_FLAG in (sys.argv[1:] if argv is None else argv)
    raw = ""
    if not report:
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

    disabled = (os.environ.get(DISABLE_ENV) or "").strip().lower() in DISABLE_VALUES
    if disabled or not switched_on(HOOK_NAME, os.environ):
        return _emit([SWITCHED_OFF], report) if report else 0

    # A host with no adapter sends nothing and says nothing: no
    # token is read, no folder is read, no request is made.
    if _host(payload) != HOST_CLAUDE:
        return _emit([NO_ADAPTER], report) if report else 0

    event = payload.get("source")
    if isinstance(event, str) and event not in SYNC_ON_SOURCES:
        return 0

    session = _session_argv()
    attended = os.environ.get(ATTENDED_ENV)
    headless = attended == "0" or (session is not None and _headless(session))
    # Whether the person can see this hook's line: attended, with a terminal,
    # and not `--report`, whose plain text an agent reads. It decides
    # `client.shown` and nothing else.
    shown = attended == "1" and not headless and not report

    # A payload that names no event is not a session anyone can act on.
    speaks = report or isinstance(event, str)

    # Only a token from the credential store: `PLEXARM_TOKEN` can be planted
    # by a repository's tracked settings, and this hook sends on its behalf.
    token, source = resolve_token_with_source(os.environ)
    if not token or source != "store":
        missing = NO_TOKEN_IN_STORE if store_was_read() else STORE_UNREADABLE
        return _emit([missing] if speaks else [], report)

    # The plugin's agents load whenever the plugin does, and this hook runs
    # only when it is loaded: no setting source decides them. So a session
    # whose sources cannot be told still sends them, and only them.
    loaded = _loaded_scopes(session)
    scopes = (loaded if loaded is not None else frozenset()) | {SCOPE_PLUGIN}
    undetermined = [UNDETERMINED_SOURCES] if loaded is None and speaks else []
    # The session loads Claude's person-level agents from another folder: send
    # none of those. The other tools' person folders are not Claude's.
    skipped_user = SCOPE_USER in scopes and _user_config_elsewhere(_user_home())
    skipped_lines = undetermined + ([USER_SCOPE_ELSEWHERE] if skipped_user and speaks else [])

    # An unreadable session folder under `--report` is no folder: no repository scope.
    cwd = _session_cwd() if report else payload.get("cwd")
    found, overflowed = _discover(cwd if isinstance(cwd, str) else "", scopes, not report, not skipped_user)
    if not found:
        return _emit(skipped_lines + ([NO_AGENT_FILES] if report else []), report)
    agents, scope_of, local_lines = _resolve(found)
    winners, losers = _winners(found)
    files = {alias: entry for alias, entry in winners.items() if alias in scope_of}

    status, answer = sync(token, agents, client_of(shown))
    if status != 200:
        return _emit(undetermined + ([no_send_line(status)] if speaks else []), report)

    person = None if report else person_line(answer, files, losers)
    lines = [report_line(answer, scope_of)] if report else ([person] if person else [])
    if overflowed:
        lines.append(
            f"Plexarm: stopped reading agent definitions at {MAX_AGENTS_SENT}; "
            "some were not sent."
        )
    told = notice(answer, scope_of, files)
    if told:
        lines.append(told)
    told_lines = line_notice(answer, scope_of)
    if told_lines:
        lines.append(told_lines)
    lines.extend(local_lines)
    lines.extend(skipped_lines)
    told_updated = updated_notice(answer, scope_of)
    if told_updated:
        lines.append(told_updated)
    return _emit(lines, report, person)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - a SessionStart hook must never fail loudly
        sys.exit(0)
