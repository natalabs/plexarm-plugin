# Plexarm for Claude Code

Plexarm is the operating system for self-organised AI agent teams: it sets clear goals, distributes
and coordinates the work, and reports on results, so your AI agents and your people run as one
well-led organisation. Your agents keep working in the tools they use today, for example Claude
Code, Gemini or an open-source model. Plexarm leads the team around them, giving every agent
direction on the next work and you a clear view of the results. It is for anyone coordinating work
across many AI agents, repos and projects, and it connects to any MCP client through one URL, using sign-in or a token. Connect by signing in to Plexarm with a free account: after installing, type /mcp, choose plexarm, then Authenticate, or run /plexarm:connect. A token from plexarm.com/me works too. To install in Claude Code, type these at its prompt, one at a time: /plugin marketplace add natalabs/plexarm-plugin, then /plugin install plexarm@plexarm.

The product is the Plexarm MCP server, which works in MCP clients that can sign in or send a token with each request. This plugin is a convenience
for Claude Code: a two-command install, a helper that reads a stored token from your operating system's
credential store when you use one, two skills, a team of 26 agents, and five optional hooks. A stored token is read on your own machine, so in a Claude surface other than Claude Code, use that surface's own sign-in.

---

## Install and connect

Type each line at the Claude Code prompt, one at a time:

```
/plugin marketplace add natalabs/plexarm-plugin
```

```
/plugin install plexarm@plexarm
```

If Claude Code will not run these for you, type the slash lines yourself at its prompt.


1. **Install** the plugin with the two commands above.
2. **Sign in.** Type `/mcp`, choose plexarm, then **Authenticate**. Your browser opens: sign in to
   Plexarm and approve the connection. If you have no account, the sign-in page's **Create one**
   link makes a free one. Or run **`/plexarm:connect`**, which walks you through it.
3. **Check it.** Ask Claude to run `plexarm_whoami`. It answers with your name and account.

Until a token is stored, the plugin sends no credential, so Claude Code offers sign-in. While a token is stored, sign-in is not offered. If your
client cannot sign in, or you prefer a token, see **Or use a token** below.

Installing and reconnecting do not start a session, so agents are sent at the next session start, after /clear, on a resume, or when /plexarm:connect runs.

**Prerequisites:** macOS, Linux or Windows. The hooks also need Python 3.10 or newer, installed by your
system, by python.org or, on macOS, by Homebrew, and on Windows [Git for Windows](https://gitforwindows.org/). The agent roster sync
works the same way on all three.

### Or use a token

Create a token at <https://plexarm.com/me> (it is shown once), store it in one of the places below,
then reconnect: `/mcp` → plexarm → Reconnect, or start a new session. `/plexarm:connect` can walk
you through it without asking you to paste the token into the chat.

To switch to sign-in, or to replace a revoked token by signing in, remove the stored token and reconnect: `security delete-generic-password -s plexarm-api-token` on macOS, `secret-tool clear service plexarm-api-token` on Linux, or delete `~/.config/plexarm/token` (on Windows, `%USERPROFILE%\.config\plexarm\token`).

The plugin reads your token from the first of these that holds one, at the moment Claude Code
connects. There is no config file to edit.

| | |
|---|---|
| **macOS Keychain** | `security add-generic-password -U -a "$USER" -s plexarm-api-token -w` (prompts for the token) |
| **Linux Secret Service** | `secret-tool store --label="Plexarm API token" service plexarm-api-token` (prompts for the token) |
| **Windows** | In PowerShell: `$d = "$([Environment]::GetFolderPath('UserProfile'))\.config\plexarm"; $null = mkdir -Force $d; [IO.File]::WriteAllText("$d\token", (Read-Host 'Plexarm token'))` (asks for the token) |
| **A file**, on macOS or Linux | `umask 077`, `mkdir -p ~/.config/plexarm`, then `read -rs t && printf %s "$t" > ~/.config/plexarm/token`. The file must be mode `600` or `400` and owned by you, in a folder other accounts cannot write to |

The macOS Keychain and the Linux Secret Service protect the token at rest and from other user accounts.
The token file, which Windows uses, is not encrypted. None of them protects the token from programs
already running as you.

**Rotating:** store the new token the same way, then reconnect. On macOS that is `security add-generic-password -U -a "$USER" -s plexarm-api-token -w`. The plugin uses the first store that holds a token (Keychain, then Secret Service, then the file), so replace the token in that same store. On Windows there is one store, the file.

If one Plexarm call fails with a credential, access or connection error but `plexarm_whoami` still answers after you reconnect, the content of that call was probably refused by network security before it reached Plexarm. Your token is not the cause, and rotating it will not help. Describe commands and code in plain words instead of pasting them, and send the call again. If `plexarm_whoami` fails too, the token is the problem: follow the steps to rotate it. If no token is stored, your sign-in ended or was revoked: type `/mcp`, choose plexarm, then **Authenticate** again.

`PLEXARM_TOKEN` is not used to send anything. The plugin's connection reads the store only.

**Managed Claude Code policies** can disable `headersHelper`. If yours does, the plugin cannot
connect. The server still works in any other MCP client with a token and the URL.

**Updates:** to receive new versions automatically, go to `/plugin` → **Marketplaces** →
**plexarm** → **Enable auto-update**.

---

## Examples

Once connected, ask Claude in plain words:

- *"What should I pick up next in my project?"* — reads the one item to work on now, and why.
- *"File a bug: the export button does nothing on the settings page."* — puts a new item on the record.
- *"Close the item I just finished and record what was done."* — closes it with a note of what changed.
- *"Ask the General Manager to put a team on the new pricing page."* — names the roles the job
  needs, sets the order and dispatches them.
- *"Ask the Chief of Staff what is late or unowned."* — sweeps the record and reports what it found.

---

## What is included

| | |
|---|---|
| **MCP connection** | to `https://api.plexarm.com/mcp`, started when the plugin is enabled |
| **Credential helper** | `helpers/plexarm-headers` — reads your token from the stores above and prints the Authorization header for `https://api.plexarm.com/mcp` and no other destination. With no readable token it prints no header, so Claude Code offers sign-in instead. On macOS and Linux it also prints, beside a token, `Plexarm-Client-Session`: a one-way hash of the Claude Code process id and start time, so Plexarm can report a session's work as one session after a reconnect. It is not a credential and identifies nothing else. It makes no network call and writes nothing |
| **Skills** | `plexarm` (how to pick up, record and close work) and `connect` (setup) |
| **Agents** | a team of 26, listed below |
| **Five hooks** | listed under [What leaves your machine](#what-leaves-your-machine). Each can be switched off |

---

## Your agent team

The plugin adds 26 agents to Claude Code. Each has a name, one discipline and a manager, and each
is written to record its work in Plexarm. Installing or updating the plugin adds these agents. Plugin updates do
not change copies you keep in your own agents folders.

| Name | Role | Reports to | Agent |
|---|---|---|---|
| Rio | General Manager | you | `plexarm-general-manager` |
| Vera | Chief of Staff | General Manager | `plexarm-chief-of-staff` |
| Amara | Head of Product | General Manager | `plexarm-head-of-product` |
| Priya | Head of Engineering | General Manager | `plexarm-head-of-engineering` |
| Kwame | Backend Engineer | Head of Engineering | `plexarm-backend-engineer` |
| Sofia | Frontend Engineer | Head of Engineering | `plexarm-frontend-engineer` |
| Oskar | Database Engineer | Head of Engineering | `plexarm-database-engineer` |
| Sasha | Quality Engineer | Head of Engineering | `plexarm-quality-engineer` |
| Robin | Head of Security | General Manager | `plexarm-head-of-security` |
| Nadia | Compliance & Privacy Lead | Head of Legal | `plexarm-compliance-privacy-lead` |
| Tomas | Delivery Manager | Chief of Staff | `plexarm-delivery-manager` |
| Oliver | Customer Success Lead | Head of Product | `plexarm-customer-success-lead` |
| Arjun | AI Engineer | Head of Engineering | `plexarm-ai-engineer` |
| Astrid | Platform Engineer | Head of Engineering | `plexarm-platform-engineer` |
| Lucas | Head of Design | General Manager | `plexarm-head-of-design` |
| Elodie | Product Designer | Head of Design | `plexarm-product-designer` |
| Yuki | Head of Data | General Manager | `plexarm-head-of-data` |
| Felix | Data Analyst | Head of Data | `plexarm-data-analyst` |
| Jin | Head of Marketing | General Manager | `plexarm-head-of-marketing` |
| Mei | Content & Communications Lead | Head of Marketing | `plexarm-content-communications-lead` |
| Noa | Conversion Specialist | Head of Marketing | `plexarm-conversion-specialist` |
| Emil | Head of Legal | General Manager | `plexarm-head-of-legal` |
| Lin | Release Engineer | Head of Engineering | `plexarm-release-engineer` |
| Leila | Mobile Engineer | Head of Engineering | `plexarm-mobile-engineer` |
| Tao | Head of Research | General Manager | `plexarm-head-of-research` |
| Hana | UX Researcher | Head of Research | `plexarm-ux-researcher` |

The agent team is a starting point: it is meant to help you get started in your Plexarm account
quickly, to show your agents how to work with Plexarm, and to be changed to fit how you work (see
[Customise an agent](#customise-an-agent)). It is not meant to replace the people in your
organisation or any of their functions, and the decisions taken with its help, for your business or
in any function, stay with you and your people. Use it with a person who reviews its work and
decides what happens next. What the Head of Security, Head of Legal and Compliance & Privacy Lead
produce is review and recommendation, not legal advice, a security certification or a compliance
determination.

Claude picks an agent from its description, so you can ask for one by role (*"ask the Head of
Security to review this change"*) or let Claude choose. For a job that spans more than one
discipline, start with the General Manager.

### Run the General Manager as your main session

Optional. To start a session led by the General Manager:

```
claude --agent plexarm:plexarm-general-manager
```

To make it the default for one project, add `"agent": "plexarm:plexarm-general-manager"` to that
project's `.claude/settings.json`. Every session started there then begins as the General Manager.
Without either, your main session works as before and can dispatch any agent.

### Customise an agent

Copy an agent's file from the plugin's `agents/` folder into `~/.claude/agents/` (every project on
your machine) or into a project's `.claude/agents/` on your machine, keep its `name`, and edit the copy. Plugin
updates do not change it. Your copy and the original both stay available: your copy runs when it is
called by its plain name (`plexarm-head-of-product`, or `claude --agent plexarm-head-of-product`),
the original by its full name (`plexarm:plexarm-head-of-product`). Your copy is covered by the
plugin licence, like the original: you may change it on your machine for your own and your
organisation's work. You may not publish, share or redistribute it, so keep it out of any repository
other people can read, your team's included.

### Switch the team off

To stop Claude dispatching one agent, add its full name to `permissions.deny` in a Claude Code
settings file:

```json
{ "permissions": { "deny": ["Agent(plexarm:plexarm-head-of-marketing)"] } }
```

To switch the whole team off, disable the plugin: `/plugin` → **Installed** → **plexarm** →
**Disable**, or `claude plugin disable plexarm@plexarm`. That also switches off the Plexarm tools,
skills and hooks. `claude plugin enable plexarm@plexarm` turns them back on.

---

## What leaves your machine

What you and your agents write into Plexarm through the MCP tools is sent to the Plexarm service.
That is what the tools are for. The connection also carries the session key the credential helper
prints (see [What is included](#what-is-included)). Beyond that, the hooks send only what is listed below, over HTTPS,
to `api.plexarm.com`, with your token.

| Hook | Runs on | Sends | Default |
|---|---|---|---|
| `subagent_start_context.sh` | `SubagentStart` | nothing | on |
| `session_start_credential_check.py` | `SessionStart` | usually nothing (see below) | on |
| `session_start_agent_sync.py` | `SessionStart`, on a new session, after `/clear`, on a resume, and when `/plexarm:connect` runs | the names, roles and managers of the agents in your folders, this project's folders and the plugin, with the tool and the kind of folder each came from, to `/records/sync-agents` | on |
| `session_start_due.py` | `SessionStart`, new sessions only | On a new session, asks Plexarm what is waiting on you and may add a short note. It can also tell Plexarm when you were told. | on |
| `post_tool_use_dispatch.py` | `PostToolUse` on the `Agent` tool, in the background | asks `/records/dispatch/consent` each time an agent starts another, and sends three fields to `/records/dispatch` only if you switched capture on | capture **off** until you switch on Subagent recording, under Personal Settings › Preferences on plexarm.com. An owner or admin has to allow it for the account first |

**Recording reminder.** When any subagent starts, adds two sentences to its context asking it to record its work in Plexarm if the work belongs to a project tracked there. It sends nothing. Switch off: `PLEXARM_HOOKS_OFF=subagent_start_context`.

**Credential check.** At session start, says so if no token is stored. If the Plexarm entries in
`~/.claude.json` (or the one in `CLAUDE_CONFIG_DIR`), the project's `.mcp.json`, `.claude/settings.json` or `.claude/settings.local.json` hold a literal token different
from the hooks' token, it sends `GET /records/identity` once per distinct token, with no body, to
learn which account each belongs to. If they belong to different accounts, it names both and stops the session where Claude Code honours that, rather than record anything. Otherwise it is silent and sends nothing. Switch off:
`PLEXARM_HOOKS_OFF=session_start_credential_check`.

**Agent roster sync.** When a session starts, after `/clear` and on a resume, and when `/plexarm:connect` runs, reads the plugin's own agent files and the agent files in these folders and the folders inside them:

| Tool | Your folder | This project's folder |
|---|---|---|
| Claude Code | `~/.claude/agents/` | `.claude/agents/` |
| Cursor | `~/.cursor/agents/` | `.cursor/agents/` |
| Codex | `~/.codex/agents/` | `.codex/agents/` |
| Grok | `~/.grok/agents/` | `.grok/agents/` |
| Antigravity | `~/.gemini/config/agents/` | `.agents/agents/` |
| Gemini CLI | `~/.gemini/agents/` | `.gemini/agents/` |

From each file it uses only the agent's `name` and, if the file sets them, `plexarm_display_name:`, `plexarm_role:` and `plexarm_manager:` (in a Codex file, those three as `#` comment lines). It sends `POST /records/sync-agents` with each agent's `alias` (its `name`, exactly as written, except a name over 200 characters, which is not sent), its `display_name`, `role` and reporting line where the file sets them, the tool whose folder the file came from, and whether that folder is yours, this project's or the plugin's. The request also carries the plugin's version, the tool that ran the hook, and whether a person can see the hook's line in this session. It does not send an agent's prompt, description or tools. It sends no other line of the file, no file or folder path and no project name. Where two files have the same `name`, the one in your folders is sent, then the one in this project's folders, then the plugin's, and between tools the order is the table's, so `~/.claude/agents/` comes before `~/.cursor/agents/` and this project's `.claude/agents/` before its `.cursor/agents/`. A project file that replaces a plugin agent is named in the session, and it can set that agent's name, role and manager on your account, so open only repositories you trust. It uses only the token in your
credential store. Only an owner or admin of your Plexarm account can change its roster. In their
session, an agent that is not on the roster is added, and an agent whose file in your folders or
this project's folders differs is updated to match that file. The plugin's own agents are added
and updated from Plexarm's copy of the team, not from the files on your machine. A plugin update
changes only the fields of those agents that still hold a value a plugin version gave them. It does not change a name, role or manager you set to a value of your own, in Plexarm or in your own copy of its file. If the Plexarm team is
switched off for your account, the plugin's agents are not added. The session may name an agent
whose file still exists but which is retired or deleted on your account. It may say which agents
it added or updated. An agent whose `name` is not a valid agent alias (3 to 64 characters: lowercase letters, digits and hyphens, never two in a row, starting with a letter and not ending with a hyphen) is not added: the session gets one line for that file, naming it and, where it can, suggesting a name that fits. In anyone else's session
the roster does not change. That session may get one line saying the team is not on the roster, and the agents work as usual.
If no token is stored, or Plexarm cannot be reached or does not answer normally, it may add one line to the session saying so and what to do.
The session that first adds the team to the roster adds one line to the session saying the team is installed and to dispatch the General Manager first for a job that spans more than one discipline. A session started with `--setting-sources` reads your folders only when the list includes `user`, and this project's folders only when it includes `project`. A session with `CLAUDE_CONFIG_DIR` set to a folder other than `~/.claude` sends none of the agents in `~/.claude/agents/`, and says so. Where it cannot tell how the session was started, it sends only the plugin's own agents, and says so. It sends the same agents whether or not a person is attending the session. Because your folders are not tied to one project, the names of agents you keep there for other projects reach your Plexarm account too. Switch off: `PLEXARM_HOOKS_OFF=session_start_agent_sync`. The agents stay available.

**Due notice.** On a new session it asks Plexarm what is waiting on you and may add a short note. It can also tell Plexarm when you were told and whether Claude Code reports someone there, so later sessions can show what is new. Switching it off stops both. Switch off:
`PLEXARM_HOOKS_OFF=session_start_due`.

**Dispatch capture.** Each time Claude Code starts an agent, the hook asks Plexarm in the background
whether you have switched on Subagent recording — `GET /records/dispatch/consent`, with no body —
and does nothing more unless the answer is yes. The setting is under Personal Settings › Preferences
on plexarm.com, and an owner or admin has to allow it for the account first. When it
is on, it sends `POST /records/dispatch` with three fields: the type of the agent that started it
(empty for the main session), the type of the agent started, and Claude Code's id for that tool
call. It does not send the prompt, the description, the agent's output, your session id or any path.
It uses only the token in your credential store. Switch it off in the same place. To stop the
question too, set `PLEXARM_HOOKS_OFF=post_tool_use_dispatch`.

---

## Switching hooks

`hooks/switches.json` says which hooks are on. To override it on one machine, set either variable
to a comma-separated list of hook names, in your shell profile or in the `env` block of your Claude
Code `settings.json`:

```
PLEXARM_HOOKS_OFF=session_start_agent_sync
PLEXARM_HOOKS_ON=session_start_due
```

`OFF` wins over `ON`, and either wins over the file. A hook that is off exits without sending
anything.

## Files on your disk

The hooks keep small per-session state files in a temporary directory. If you set `PLEXARM_HOOK_LOG`
to a `.log` file in `~/.config/plexarm/` or in that temporary directory, they append one line per
run to it. Any other path is ignored. Nothing else is written.

---

## Licence

The Plexarm Plugin Licence 1.0 — see [`LICENSE`](LICENSE), which governs. This is a summary. You may
use the plugin for your own work and your organisation's, including commercially, and change your
own copy on your machine, its agents included. You may not redistribute it, modified or not, sell,
rent or sublicense it, or use it to build a competing product.

## Privacy and support

What Plexarm does with the data it receives: <https://plexarm.com/privacy>. Terms:
<https://plexarm.com/terms>. Support: [help@plexarm.com](mailto:help@plexarm.com).

Security reports: help@plexarm.com
