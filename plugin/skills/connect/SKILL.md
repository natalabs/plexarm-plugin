---
name: connect
description: Connect this Claude to the user's Plexarm account — sign in first, with a token as the second way — and confirm with plexarm_whoami. Use when the user asks how to start using Plexarm, what to do after installing the plugin, why a Plexarm tool answered "No Plexarm token was found" or a 401, or how to rotate a token.
---

# Connect to Plexarm

The plugin is installed; this skill gets it connected and its agents onto the account. There are
two ways to connect: **sign in** (the first, and the one to offer) or **a token** (for clients that
cannot sign in). You do the steps **with** the user, not for them. `/mcp` and `/plexarm:connect`
are slash commands: ask the user to type them. A token is the user's own and must never pass through
this chat. Do not ask for it.

## 1. Is it already connected?

Call `plexarm_whoami`. If it answers with the person and the account, they are connected: skip to
step 4. If the `plexarm_*` tools are not there, go on to step 2. If a call fails with a 401 or
"not accepted", run the presence check in step 3. If a token is stored, it is wrong or revoked: go
to step 3, because sign-in is not offered while a token is stored. If none is stored, they were
signed in and the sign-in has ended or was revoked: `/mcp` → plexarm → **Authenticate** again. Do
not have them create a token.

## 2. Sign in

Tell the user how, for the client they are in:

- **Claude Code:** type `/mcp`, choose **plexarm**, then **Authenticate**. A browser opens. They sign
  in to Plexarm and approve the connection, then come back. If they have no account, the sign-in
  page's **Create one** link makes a free one. The tools work after that.
- **Another MCP client:** use that client's own connect or sign-in for a remote MCP server, with the
  address `https://api.plexarm.com/mcp`.

Then go to step 4. If the client cannot sign in, use a token instead (step 3). Sign-in is offered
only while no token is stored.

## 3. Or use a token

Use this only when the client cannot sign in, or the user prefers a token. If a token is already
stored, the plugin uses it and there is nothing to sign in to.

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
store a new one the same way, or remove it and sign in (below). The plugin uses the first store that
holds a token (Keychain, then Secret Service, then the file), so replace the token in that same store.

If none is stored, ask the user to create a token at <https://plexarm.com/me>. **It is shown once**,
so they keep the page open until it is stored. Give exactly one of these, for their operating
system, to run in their own terminal. Each **prompts** for the token, so it never enters the shell
history and never enters this conversation.

| | |
|---|---|
| macOS | `security add-generic-password -U -a "$USER" -s plexarm-api-token -w` — press return, paste at the prompt |
| Linux with a Secret Service | `secret-tool store --label="Plexarm API token" service plexarm-api-token` |
| Windows, in PowerShell | `$d = "$([Environment]::GetFolderPath('UserProfile'))\.config\plexarm"; $null = mkdir -Force $d; [IO.File]::WriteAllText("$d\token", (Read-Host 'Plexarm token'))` |
| macOS or Linux, a file | `umask 077; mkdir -p ~/.config/plexarm; read -rs t && printf %s "$t" > ~/.config/plexarm/token` |

On Windows use the PowerShell line, in PowerShell and not in Git Bash. The Windows Credential Manager is not read.

To switch from a token to sign-in, or to replace a revoked token by signing in, remove the stored
token (the one the check above found) and reconnect. Sign-in is not offered while a token is stored.

| | |
|---|---|
| macOS | `security delete-generic-password -s plexarm-api-token` |
| Linux with a Secret Service | `secret-tool clear service plexarm-api-token` |
| macOS or Linux, a file | `rm ~/.config/plexarm/token` |
| Windows, in PowerShell | `Remove-Item "$([Environment]::GetFolderPath('UserProfile'))\.config\plexarm\token"` |

Then `/mcp` → plexarm → Reconnect, and sign in (step 2).

⛔ If the user pastes the token into the chat, tell them it is now in a transcript and should be
revoked at <https://plexarm.com/me> and replaced. Do not store a token you were given in chat.

## 4. Confirm

After signing in, call `plexarm_whoami`. After storing a token, first **`/mcp` → plexarm →
Reconnect** (or start a new session), because the plugin reads the store once, when it connects. A good answer names the person and the
account and lists the projects they can reach — say those back to the user. That is "connected".

## 5. Send the agents and say how many the account holds

Installing the plugin, `/reload-plugins` and a reconnect start no session event, so run the sync
yourself. It is the same one that runs at session start: it reads the agent files in your own agent folders and in those of the folder the session started in, for Claude Code and the other supported tools, wherever you run it from, sends each one's name, role and manager, and can add and update agents.

Before you run it, tell the user: it sends the names, roles and reporting lines of the agent files in their own agent folders and this project's, for Claude Code and the other tools the plugin README lists, to their Plexarm account, and that PLEXARM_HOOKS_OFF=session_start_agent_sync switches it off. Run it only when the user is connecting or has asked for it.

```sh
"${CLAUDE_PLUGIN_ROOT}/hooks/session_start_agent_sync.py" --report
```

It runs the same way on macOS, Linux and Windows. On Windows it starts through Git Bash, so the
command above works from the Bash tool there too.

Give the user what it prints. If it says nothing was sent, do what that line says. If it says only
the plugin's agents were sent because it could not tell how the session was started, the user's own
and this project's agents can be added by name with `plexarm_add_agents`. If you are not allowed to
run it, ask the user to type `/clear`, which runs the same sync at the cost of this conversation, or
to start a new session.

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
- ⛔ **Do not open the plugin's agents one at a time** with `plexarm_open_agent` to close a gap. The
  alias must be the file's `name`: never invent a naming scheme or ask the user to choose one.
  `plexarm_update` changes an agent's display name, role or manager in place, so nothing needs deleting and
  opening again, and a deleted agent keeps its alias.

Then point them at the `plexarm` skill: start a session with `plexarm_next`, record work as it
finishes with `plexarm_close` and `plexarm_record`.

## If it still does not connect

- The tool answers *"No Plexarm token was found on this machine"* — nothing is signed in and no
  token is stored. Sign in (step 2), or store a token (step 3) and reconnect.
- *"That credential was not accepted"* — run the presence check in step 3. If no token is stored,
  they were signed in and the sign-in has ended or was revoked: `/mcp` → plexarm → **Authenticate**
  again. If a token is stored, it is wrong or revoked, and sign-in is not offered while a token is
  stored: store a new token (step 3), or remove the stored token and sign in (step 3, "remove the
  stored token").
- If one Plexarm call fails with a credential, access or connection error but plexarm_whoami still answers after you reconnect, the content of that call was probably refused by network security before it reached Plexarm. Your token is not the cause, and rotating it will not help. Describe commands and code in plain words instead of pasting them, and send the call again. If plexarm_whoami fails too, the token is the problem: store a new token (step 3).
- A managed enterprise policy can switch the plugin's credential helper off. Then the plugin has no
  credential path at all; the server still works in any other MCP client with a token and the URL
  `https://api.plexarm.com/mcp`.
