# Plexarm for Claude Code

Plexarm is the operating system for self-organised AI agent teams: it sets clear goals, distributes
and coordinates the work, and reports on results, so your AI agents and your people run as one
well-led organisation. Your agents keep working in the tools they use today, for example Claude
Code, Gemini or an open-source model. Plexarm leads the team around them, giving every agent
direction on the next work and you a clear view of the results. It is for anyone coordinating work
across many AI agents, repos and projects, and it connects to MCP clients through one URL, using sign-in or a token. Connect by signing in: after installing, type /plexarm:connect and approve in your browser. On Windows, or where no browser can open, use a token from plexarm.com/me/tokens. To install in Claude Code, type these at its prompt, one at a time: /plugin marketplace add natalabs/plexarm-plugin, then /plugin install plexarm@plexarm.

This plugin is a convenience for Claude Code. It installs with two commands and adds a helper that connects with your sign-in or stored token, three skills, a team of 26 agents, and five optional hooks. Plexarm works without it, and each hook can be switched off. In a Claude surface other than Claude Code, use that surface's own sign-in.

---

## Install and connect

Type each line at the Claude Code prompt, one at a time:

```
/plugin marketplace add natalabs/plexarm-plugin
```

```
/plugin install plexarm@plexarm
```


1. **Install** the plugin with the two commands above.
2. **Sign in.** Type `/plexarm:connect`. Your browser opens: sign in to Plexarm, choose the account
   and approve. If you have no account, the sign-in page's **Create one** link makes one.
3. **Reconnect.** When it finishes, type `/mcp`, choose plexarm, then **Reconnect**. Do not choose
   **Authenticate**.
4. **Check it.** Ask Claude to run `plexarm_whoami`. It answers with your name and account.

This one sign-in connects the Plexarm tools and the hooks. Claude Code's own sign-in (`/mcp`,
plexarm, **Authenticate**) connects the tools but not the hooks. On macOS and Linux, on a computer
where a browser can open, you need no token. On Windows, and where no browser can open (an SSH
session, for example), use a token: see [Or use a token](#or-use-a-token).

Installing and reconnecting do not start a session, so agents are sent at the next session start, after `/clear`, on a resume, or when `/plexarm:connect` runs.

While the plugin is signed in, it uses the sign-in even if a token is also stored. If a token is stored when you sign in, `/plexarm:connect` asks whether to remove it. `/plexarm:sign-out` signs the plugin out on this computer and asks Plexarm to end its sign-in. The plugin then uses a stored token, if there is one.

You stay signed in across sessions. You may be asked to sign in again, for example after a time limit, after a period without use, or when the connection is ended on plexarm.com. Run `/plexarm:connect` again when that happens. The plugin's sign-in is listed under **Your app connections** in **Your profile** at plexarm.com, as an app on your computer. You can disconnect it there.

The plugin keeps its sign-in in the macOS Keychain or, on Linux, in the Secret Service. On Linux without a Secret Service it keeps it in the file `~/.config/plexarm/grant`, and that file is not encrypted. A stored token is kept in one of the places listed below. The token file, on any system, is not encrypted. None of these keeps it from programs already running as you.

**Prerequisites:** macOS, Linux or Windows. The hooks also need Python 3.10 or newer, installed by your
system, by python.org or, on macOS, by Homebrew, and on Windows [Git for Windows](https://gitforwindows.org/).
Signing in with `/plexarm:connect` needs Python 3 and, on macOS and Linux, `curl` and `lockf` or `flock`.
The plugin's sign-in does not work with Claude Code older than 2.1.248. With an older version, use a token.

**Updates:** to receive new versions automatically, go to `/plugin` → **Marketplaces** →
**plexarm** → **Enable auto-update**.

**Installed version:** to see which version of the plugin you have, run `claude plugin list` in a terminal.

### Or use a token

Create a token at <https://plexarm.com/me/tokens> (it is shown once), store it in one of the places below,
then reconnect: `/mcp` → plexarm → Reconnect. `/plexarm:connect` can walk you through it without
asking you to paste the token into the chat.

The plugin reads your token from the first of these that holds one, at the moment Claude Code
connects. There is no config file to edit.

| | |
|---|---|
| **macOS Keychain** | `security add-generic-password -U -a "$USER" -s plexarm-api-token -w` (prompts for the token) |
| **Linux Secret Service** | `secret-tool store --label="Plexarm API token" service plexarm-api-token` (prompts for the token) |
| **Windows** | In PowerShell: `$d = "$([Environment]::GetFolderPath('UserProfile'))\.config\plexarm"; $null = mkdir -Force $d; [IO.File]::WriteAllText("$d\token", (Read-Host 'Plexarm token'))` (asks for the token) |
| **A file**, on macOS or Linux | `umask 077`, `mkdir -p ~/.config/plexarm`, then `read -rs t && printf %s "$t" > ~/.config/plexarm/token`. The file must be mode `600` or `400` and owned by you, in a folder other accounts cannot write to |

**Rotating:** store the new token the same way, then reconnect. The plugin uses the first store that holds a token (Keychain, then Secret Service, then the file), so replace the token in that same store. On Windows there is one store, the file.

**Removing** a token by hand: `security delete-generic-password -s plexarm-api-token` on macOS, `secret-tool clear service plexarm-api-token` on Linux, or delete `~/.config/plexarm/token` (on Windows, `%USERPROFILE%\.config\plexarm\token`).

`PLEXARM_TOKEN` is not used to send anything. The plugin's connection reads the store only.

---

## Troubleshooting

**An agent has no Plexarm tools.** With Claude Code's Agent Teams, an agent started with a name can come up without them. Type `/mcp`, press Esc, and start the agent again. A subagent started without a name is the alternative.

**A call fails but `plexarm_whoami` still answers.** Your token is not the cause. Describe commands and code in plain words and send the call again.

**`plexarm_whoami` fails too.** The credential is the problem. If the plugin's sign-in has ended, type `/plexarm:connect`. With a token, rotate it as described above.

**Managed Claude Code policies** can disable `headersHelper`. If yours does, the plugin cannot connect. The server still works in any other MCP client with a token and the URL.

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
| **Credential helper** | `helpers/plexarm-headers` reads the plugin's sign-in, or your token, from the stores above and prints the Authorization header for `https://api.plexarm.com/mcp` and no other destination. With the sign-in, it checks the key with `GET /records/identity` and, when the key is about to expire or has been refused, renews it through `/token` and stores the new one in the same place. With no sign-in and no token it prints no header, so Claude Code offers its own sign-in. On macOS and Linux it also prints `Plexarm-Plugin-Version`, the plugin's version number, and `Plexarm-Client-Session`, a one-way hash of the Claude Code process id and start time, so Plexarm can group one session's work. Neither is a credential |
| **Skills** | `plexarm` (how to pick up, record and close work), `connect` (sign in and set-up) and `sign-out` |
| **Agents** | a team of 26, listed below |
| **Five hooks** | listed under [What leaves your machine](#what-leaves-your-machine). Each can be switched off |

---

## Your agent team

The plugin adds 26 agents to Claude Code. Each has a name, one discipline and a manager, and each
is written to record its work in Plexarm.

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

The team is a starting point. Change it to fit how you work, and have a person review its work and
decide. The Head of Security, Head of Legal and Compliance & Privacy Lead review and recommend.
Their work is not legal advice, a security certification or a compliance determination.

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
your machine) or into a project's `.claude/agents/`, keep its `name`, and edit the copy. Plugin
updates do not change it. Your copy and the original both stay available: your copy runs when it is
called by its plain name (`plexarm-head-of-product`, or `claude --agent plexarm-head-of-product`),
the original by its full name (`plexarm:plexarm-head-of-product`). A copy is for your own and your
organisation's work. You may not publish, share or redistribute it, so keep it out of any
repository other people can read.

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
That is what the tools are for. The connection also carries the two headers the credential helper
prints (see [What is included](#what-is-included)). The calls the plugin makes of its own are
listed below. They go over HTTPS to `api.plexarm.com`. The hooks use the plugin's sign-in or your token, and some calls carry the plugin's version number.

**Signing in.** `/plexarm:connect` opens your browser at `https://api.plexarm.com/authorize`, with the plugin's client id, the address on your computer to return to, a hash of a one-time secret, a one-time value that ties the reply to this request, and the access it asks for. Plexarm then shows its sign-in page, and the plugin waits on your own computer for the reply. It stops waiting when the sign-in finishes, is refused or times out. After you approve, the plugin sends `POST /token` with the one-time approval code, the one-time secret, the address on your computer the browser returned to, the plugin's client id and `https://api.plexarm.com/mcp`. Plexarm answers with a short-lived key and a renewal key, which the plugin keeps as described above. It then sends `GET /records/identity` with the new key, to tell you which account you signed in to. If you had a sign-in already, the plugin asks Plexarm to end the old one with `POST /revoke`. If the new sign-in cannot be stored, it asks Plexarm to end that one the same way.

**Renewing.** When the short-lived key is about to expire or has been refused, the plugin sends `POST /token` with the renewal key, the plugin's client id and `https://api.plexarm.com/mcp`, and keeps the new keys. If Plexarm did not confirm that an older sign-in ended, the plugin asks again with `POST /revoke`.

**Signing out.** If the plugin is signed in, `/plexarm:sign-out` sends `POST /revoke` with the renewal key and the plugin's client id, to end the sign-in. It does the same for an older sign-in that Plexarm did not confirm as ended. It removes the sign-in from your computer whether or not Plexarm answers.

| Hook | Runs on | Sends | Default |
|---|---|---|---|
| `subagent_start_context.sh` | `SubagentStart` | nothing | on |
| `session_start_credential_check.py` | `SessionStart` | with the plugin signed in, `GET /records/identity` with the sign-in. With a stored token, nothing. In both cases, a check of each different token another Plexarm entry holds (see below) | on |
| `session_start_agent_sync.py` | `SessionStart`, on a new session, after `/clear`, on a resume, and when `/plexarm:connect` runs | the names, roles and managers of the agents in your folders, this project's folders and the plugin, with the tool and the kind of folder each came from, to `/records/sync-agents` | on |
| `session_start_due.py` | `SessionStart`, new sessions only | On a new session, asks Plexarm what is waiting on you and may add a short note. It can also tell Plexarm when you were told. | on |
| `post_tool_use_dispatch.py` | `PostToolUse` on the `Agent` tool, in the background | asks `/records/dispatch/consent` each time an agent starts another, and sends three fields to `/records/dispatch` only if you switched capture on | capture **off** until you switch on Subagent recording, under Settings › Preferences on plexarm.com. An owner or admin has to allow it for the account first |

**Recording reminder.** When any subagent starts, adds three sentences to its context. They ask it to record its work in Plexarm if the work belongs to a project tracked there. If it has no Plexarm tools, they ask it to pass what it would have recorded to the agent that started it, and to ask for `/mcp`, Esc and a restart. It sends nothing. Switch off: `PLEXARM_HOOKS_OFF=subagent_start_context`.

**Credential check.** At session start, says so if the plugin is not signed in and no token is stored, if its sign-in has ended or will end soon, if what is stored cannot be read, or if Claude Code is too old to keep the sign-in working.

- With the plugin signed in, each time it runs it sends `GET /records/identity` with the sign-in and no body, to check who the plugin's sign-in belongs to. If Plexarm refuses the key, it renews it as described under **Renewing**.
- With a stored token, it sends nothing when no other token is found.
- In both cases, if a Plexarm entry in `~/.claude.json` (or the one in `CLAUDE_CONFIG_DIR`), the project's `.mcp.json`, `.claude/settings.json` or `.claude/settings.local.json` holds a literal token that differs from the plugin's, it sends the same request with each distinct token it found there, to learn which account each belongs to. With a stored token, it sends that one too.
- If two of them belong to different accounts, it names both and stops the session where Claude Code honours that, rather than record anything.

Switch off: `PLEXARM_HOOKS_OFF=session_start_credential_check`.

**Agent roster sync.** When a session starts, after `/clear` and on a resume, and when `/plexarm:connect` runs, it reads the plugin's own agent files and the agent files in these folders and the folders inside them:

| Tool | Your folder | This project's folder |
|---|---|---|
| Claude Code | `~/.claude/agents/` | `.claude/agents/` |
| Cursor | `~/.cursor/agents/` | `.cursor/agents/` |
| Codex | `~/.codex/agents/` | `.codex/agents/` |
| Grok | `~/.grok/agents/` | `.grok/agents/` |
| Antigravity | `~/.gemini/config/agents/` | `.agents/agents/` |
| Gemini CLI | `~/.gemini/agents/` | `.gemini/agents/` |

- **Read.** From each file it uses only the agent's `name` and, if the file sets them, `plexarm_display_name:`, `plexarm_role:` and `plexarm_manager:` (in a Codex file, those three as `#` comment lines).
- **Sent.** `POST /records/sync-agents` with each agent's `alias` (its `name`, exactly as written, except a name over 200 characters, which is not sent), its `display_name`, `role` and reporting line where the file sets them, the tool whose folder the file came from, and whether that folder is yours, this project's or the plugin's. The request also carries the plugin's version, the tool that ran the hook, and whether a person can see the hook's line in this session. The same agents are sent whether or not a person is attending.
- **Not sent.** It does not send an agent's prompt, description or tools. It sends no other line of the file, no file or folder path and no project name.
- **Same name.** Where two files have the same `name`, only one is sent: the first found in your folders, then this project's folders, then the plugin's. Between tools the order is the table's, so `~/.claude/agents/` comes before `~/.cursor/agents/` and this project's `.claude/agents/` before its `.cursor/agents/`.
- **Who can change the roster.** Only an owner or admin of your Plexarm account. In their session, an agent that is not on the roster is added, and an active agent whose file in your folders or this project's folders differs is updated to match that file, where Plexarm accepts the change. The plugin's own agents are added and updated from Plexarm's copy of the team, not from the files on your machine. A plugin update changes only the fields of those agents that still hold a value a plugin version gave them. It does not change a name, role or manager you set to a value of your own, in Plexarm or in your own copy of its file. If the Plexarm team is switched off for your account, the plugin's agents are not added. In anyone else's session the roster does not change.
- **A project file that replaces a plugin agent** is named in the session, and it can set that agent's name, role and manager on your account.
- **What the session may say.** For example, which agents were added or updated, or that an agent whose file still exists is retired or deleted on your account. There is one line for a file whose `name` is not a valid agent alias (3 to 64 characters: lowercase letters, digits and hyphens, never two in a row, starting with a letter and not ending with a hyphen), naming it and, where it can, suggesting a name that fits. The first time the team is added, one line says the team is installed and to dispatch the General Manager first for a job that spans more than one discipline. In anyone else's session, one line may say the team is not on the roster. If the plugin is not signed in and no token is stored, or Plexarm cannot be reached or does not answer normally, it may add one line to the session saying so and what to do.
- **Where the files come from.** A session started with `--setting-sources` reads your folders only when the list includes `user`, and this project's folders only when it includes `project`. A session with `CLAUDE_CONFIG_DIR` set to a folder other than `~/.claude` sends none of the agents in `~/.claude/agents/`, and says so. Where it cannot tell how the session was started, it sends only the plugin's own agents, and says so. Your folders are not tied to one project, so the names of agents you keep there for other projects reach your Plexarm account too.

Switch off: `PLEXARM_HOOKS_OFF=session_start_agent_sync`. The agents stay available.

**Due notice.** On a new session it asks Plexarm what is waiting on you and may add a short note. It can also tell Plexarm when you were told and whether Claude Code reports someone there, so later sessions can show what is new. Switching it off stops both. Switch off: `PLEXARM_HOOKS_OFF=session_start_due`.

**Dispatch capture.** Each time Claude Code starts an agent, the hook asks Plexarm in the background
whether you have switched on Subagent recording (`GET /records/dispatch/consent`, with no body)
and does nothing more unless the answer is yes. The setting is under Settings › Preferences
on plexarm.com, and an owner or admin has to allow it for the account first. When it
is on, it sends `POST /records/dispatch` with three fields: the type of the agent that started it
(empty for the main session), the type of the agent started, and Claude Code's id for that tool
call. It does not send the prompt, the description, the agent's output, your session id or any path.
If Plexarm answers that it is busy, the hook may send the same three fields once more after a
short wait. Each attempt carries its number in the `X-Plexarm-Attempt` header.
Switch it off in the same place. To stop the question too, set `PLEXARM_HOOKS_OFF=post_tool_use_dispatch`.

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

The hooks keep small per-session state files in a temporary directory, including one holding the date a sign-in warning was last shown. The plugin keeps its sign-in as described under **Install and connect**. To renew the sign-in without two sessions doing it at once, it also keeps a lock file, `~/.config/plexarm/refresh.lock`. If you set `PLEXARM_HOOK_LOG`
to a `.log` file in `~/.config/plexarm/` or in that temporary directory, the credential check and the
recording reminder append a line to it when they run. Any other path is ignored.

---

## Licence

The Plexarm Plugin Licence 1.0 — see [`LICENSE`](LICENSE), which governs. This is a summary. You may
use the plugin for your own work and your organisation's, including commercially, and change your
own copy on your machine, its agents included. You may not redistribute it, modified or not, sell,
rent or sublicense it, or use it to build a competing product.

## Privacy and support

What Plexarm does with the data it receives: <https://plexarm.com/privacy>. Terms:
<https://plexarm.com/terms>. Support and security reports: [help@plexarm.com](mailto:help@plexarm.com).
