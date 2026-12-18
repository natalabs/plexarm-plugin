---
name: connect
description: Connect this Claude to the user's Plexarm account — sign the plugin in, in the browser, with /plexarm:connect, with a token as the second way — and confirm with plexarm_whoami. Use when the user asks how to start using Plexarm, what to do after installing the plugin, why a Plexarm tool answered "No Plexarm token was found" or a 401, when the plugin's sign-in has ended, or how to rotate a token.
---

# Connect to Plexarm

The plugin is installed. This skill gets it connected and its agents onto the account. There are
two ways to connect: **sign in** (the first, and the one to offer) or **a token** (for a computer
where no browser can open, or if the user prefers a token). One sign-in connects the Plexarm tools
and the hooks. You do the steps **with** the user, not for them. `/mcp` and `/plexarm:connect` are
slash commands: ask the user to type them. A token is the user's own and must not pass through
this chat. Do not ask for it.

## 1. Is it already connected?

Call `plexarm_whoami`. If it answers with the person and the account, the tools are connected. If
the session started with a Plexarm line saying the plugin is not signed in, or that its sign-in has
ended, go to step 2: signing in also connects the hooks. Otherwise skip to step 4. If the
`plexarm_*` tools are not there, or a call fails with a 401 or "not accepted", go to step 2.

## 2. Sign in

Run this with the Bash tool in the background (`run_in_background`), so you can read what it prints while it waits for the user:

```sh
"${CLAUDE_PLUGIN_ROOT}/helpers/plexarm-connect"
```

Before you run it, tell the user a browser window will open at plexarm.com, where they sign in and approve the connection. If they have no account, the sign-in page's **Create one** link makes one.

A few seconds after you start it, read what it has printed. If the line that starts "A browser window opened at plexarm.com" is not there yet, read once more. Give the user that line as soon as you have it, address included. The window may not have opened, and the user cannot see the command's output while it runs.

If you cannot run it in the background, tell the user before you run it: if no browser window opens, press ctrl+o to see the address to open.

When it finishes, give the user every later line it printed, in order, and do what they say:

- **"Signed in to Plexarm as …"** — the plugin is signed in. The next line asks the user to type
  `/mcp`, choose **plexarm**, then **Reconnect**, so the tools in this session use it too: ask them
  to. Then go to step 4.
- **"A Plexarm token is also stored on this computer … Remove the token from this computer?"** —
  ask the user exactly that. Only on a clear yes, run
  `"${CLAUDE_PLUGIN_ROOT}/helpers/plexarm-connect" remove-token` and give them the line it prints.
  On no, leave the token: the plugin uses its sign-in either way.
- **"The connection was not approved"**, **"The sign-in did not finish"** or **"Plexarm did not
  accept the sign-in"** — say so. The user can type `/plexarm:connect` to try again.
- **"The plugin could not open the place where it keeps its sign-in"** — give the user that line,
  then every "What the plugin found" line after it, then the closing line, in order. A line may name a
  command for the user to run, such as chmod. Do not run it yourself, and do not run connect again
  yourself. After the user has done what the lines name, they type `/plexarm:connect` to try again.
- **"This version of Claude Code is too old for the plugin's sign-in"** — say so. The user updates
  Claude Code, then types `/plexarm:connect` again, or uses a token (step 3).
- **"The plugin cannot open a browser here"** (an SSH session, or Linux with no display) or **"On
  Windows the plugin uses a token"** — use a token instead (step 3).
- **"This computer has no Python 3"** or **"The plugin's sign-in needs curl and a file-lock tool"** — the plugin cannot sign in
  here. The tools still connect through Claude Code's own sign-in: `/mcp`, choose **plexarm**, then
  **Authenticate**. The hooks need the plugin's sign-in or a token (step 3).

Do not run it again on your own after it fails, and do not retry it in a loop: each run opens a
browser in front of the user.

While the plexarm server needs sign-in, you may be offered tools whose names end in `__authenticate` or `__complete_authentication`. Do not run them for this:
they start Claude Code's own sign-in, which connects the tools but not the hooks. Use
`/plexarm:connect`. In the plexarm menu under `/mcp`, **Authenticate** is highlighted first. After
`/plexarm:connect` the user chooses **Reconnect**.

**Another MCP client:** use that client's own connect or sign-in for a remote MCP server, with the
address `https://api.plexarm.com/mcp`.

## 3. Or use a token

Use this on a computer where no browser can open, on Windows, or when the user prefers a token.
When the plugin is signed in it uses its sign-in, even if a token is also stored. `/plexarm:sign-out`
removes the sign-in from this computer, and the plugin goes back to the stored token.

Check presence only. Do not print the value.

```sh
security find-generic-password -s plexarm-api-token >/dev/null 2>&1 && echo stored || echo none   # macOS
secret-tool lookup service plexarm-api-token >/dev/null 2>&1 && echo stored || echo none                  # Linux
test -s "$HOME/.config/plexarm/token" && echo stored || echo none                                          # any POSIX machine
```

On Windows, in PowerShell, it prints True (stored) or False (none):

```powershell
Test-Path "$([Environment]::GetFolderPath('UserProfile'))\.config\plexarm\token"
```

If one says `stored` and `plexarm_whoami` still answers 401, the stored token is wrong or revoked:
store a new one the same way, or sign in (step 2). The plugin uses the first store that holds a
token (Keychain, then Secret Service, then the file), so replace the token in that same store. A
token file is read only when its mode is 600 or 400, it belongs to the user, and no other account
can write to its folder: `chmod 700 ~/.config/plexarm` and `chmod 600 ~/.config/plexarm/token`
repair it.

If none is stored, ask the user to create a token at <https://plexarm.com/me/tokens>. **It is shown once**,
so they keep the page open until it is stored. Give exactly one of these, for their operating
system, to run in their own terminal. Each **prompts** for the token, so it does not enter the shell
history or this conversation.

| | |
|---|---|
| macOS | `security add-generic-password -U -a "$USER" -s plexarm-api-token -w` — press return, paste at the prompt |
| Linux with a Secret Service | `secret-tool store --label="Plexarm API token" service plexarm-api-token` |
| Windows, in PowerShell | `$d = "$([Environment]::GetFolderPath('UserProfile'))\.config\plexarm"; $null = mkdir -Force $d; [IO.File]::WriteAllText("$d\token", (Read-Host 'Plexarm token'))` |
| macOS or Linux, a file | `umask 077; mkdir -p ~/.config/plexarm; read -rs t && printf %s "$t" > ~/.config/plexarm/token` |

On Windows use the PowerShell line, in PowerShell and not in Git Bash. The Windows Credential Manager is not read.

To switch from a token to the sign-in, sign in (step 2): it asks whether to remove the token. To
remove a stored token by hand:

| | |
|---|---|
| macOS | `security delete-generic-password -s plexarm-api-token` |
| Linux with a Secret Service | `secret-tool clear service plexarm-api-token` |
| macOS or Linux, a file | `rm ~/.config/plexarm/token` |
| Windows, in PowerShell | `Remove-Item "$([Environment]::GetFolderPath('UserProfile'))\.config\plexarm\token"` |

Then `/mcp` → plexarm → Reconnect.

If the user pastes the token into the chat, tell them it is now in a transcript and should be
revoked at <https://plexarm.com/me/tokens> and replaced. Do not store a token you were given in chat.

## 4. Confirm

After signing in with `/plexarm:connect`, or after storing a token, first **`/mcp` → plexarm →
Reconnect**, because the tools read the credential once, when they connect. Do not offer "start a
new session" instead: a session started soon after a failed connection may skip the server
altogether, and only Reconnect clears that. Then call `plexarm_whoami`. A good answer names the person and the
account and lists the projects they can reach — say those back to the user. That is "connected".

## 5. Send the agents and say how many the account holds

Installing the plugin, `/reload-plugins` and a reconnect start no session event, so run the sync
yourself. It is the same one that runs at session start. It reads the agent files in the user's own
agent folders and in the current project's, for Claude Code and the other tools the plugin README
lists, and sends each one's name, role and manager. It can add and update agents.

Before you run it, tell the user: it sends the names, roles and reporting lines of the agent files in their own agent folders and this project's, for Claude Code and the other tools the plugin README lists, to their Plexarm account, and that PLEXARM_HOOKS_OFF=session_start_agent_sync switches it off. Run it only when the user is connecting or has asked for it.

```sh
"${CLAUDE_PLUGIN_ROOT}/hooks/session_start_agent_sync.py" --report
```

It runs the same way on macOS, Linux and Windows. On Windows it starts through Git Bash, so the
command above works from the Bash tool there too.

Give the user what it prints. If it says nothing was sent, do what that line says. If it says only
the plugin's agents were sent because it could not tell how the session was started, the user's own
and this project's agents can be added by name with `plexarm_add_agents`. If you are not allowed to
run it, ask the user to type `/clear`, which runs the same sync and clears this conversation, or to
start a new session.

Then call `plexarm_whoami` again and count the aliases in `agents` that start with `plexarm-`. Tell
the user, with both numbers: **"Your account holds X of the plugin's Y agents."** Y is the plugin's
count in the line the script printed. If `agents_truncated` is true, say the count is at least X.

- **X equals Y:** done.
- **X is below Y, and the script says agents were not added because only an owner or an admin can:**
  say so plainly. Nothing is wrong with the install, and this session cannot fix it. An owner or
  admin of the account types `/plexarm:connect` in their own session.
- **X is below Y otherwise:** an agent retired or deleted on the account keeps its alias, and the sync
  does not bring it back. Name the missing aliases. An owner or admin can set each one back to
  `active` with `plexarm_update`.
- **Do not open the plugin's agents one at a time** with `plexarm_open_agent` to close a gap. The
  alias must be the file's `name`. Do not invent a naming scheme or ask the user to choose one.
  `plexarm_update` changes an agent's display name, role or manager in place, so nothing needs deleting and
  opening again, and a deleted agent keeps its alias.

Then point them at the `plexarm` skill: start a session with `plexarm_next`, record work as it
finishes with `plexarm_close` and `plexarm_record`.

## If it still does not connect

- The session started with *"the plugin's sign-in has ended"* — sign in again (step 2). If a token
  is also stored and the user would rather use it, `/plexarm:sign-out` goes back to it.
- The tool answers *"No Plexarm token was found on this machine"* or *"That credential was not
  accepted"* — sign in (step 2). On Windows, or where no browser can open, store a new token
  (step 3).
- If one Plexarm call fails but `plexarm_whoami` still answers, your token is not the cause. Describe commands and code in plain words and send the call again. If `plexarm_whoami` fails too, sign in again (step 2) or store a new token (step 3).
- A managed enterprise policy can switch the plugin's credential helper off. Then the plugin cannot
  connect, but the server still works in any other MCP client with a token and the URL
  `https://api.plexarm.com/mcp`.
