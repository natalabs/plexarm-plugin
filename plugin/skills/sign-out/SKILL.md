---
name: sign-out
description: Sign the Plexarm plugin out on this computer. It asks plexarm.com to end the plugin's sign-in, removes it from this computer whatever the answer, and says what the plugin uses next. Use when the user types /plexarm:sign-out, asks to sign out of or disconnect the Plexarm plugin, or wants to go back to a Plexarm token stored on this computer after the plugin's sign-in has ended.
---

# Sign the Plexarm plugin out

This skill signs the plugin out on this computer. You run one command and pass on what it prints, in
the words below. It touches only the plugin's sign-in. A Plexarm token stored on this computer stays
where it is, and the plugin uses it next.

## 1. Run the sign-out

Run this once, from your shell. It runs the same way on macOS, Linux and Windows (on Windows the
shell is Git Bash):

```sh
/bin/sh "${CLAUDE_PLUGIN_ROOT}/helpers/plexarm-auth" sign-out
```

It prints one line, and no credential.

## 2. Is a token still stored?

Only when step 1 printed `signed_out revoked` or `signed_out unreachable`, run this to learn what the
plugin uses next:

```sh
/bin/sh "${CLAUDE_PLUGIN_ROOT}/helpers/plexarm-auth" has-token
```

`yes` means a Plexarm token is stored on this computer. Anything else means none is.

## 3. Is this Windows?

Only when step 1 printed `none unavailable`, run this:

```sh
uname -s
```

If it starts with `MINGW`, `MSYS` or `CYGWIN`, this is Windows. There the plugin uses a stored token
and has no sign-in to remove.

## 4. Tell the user

Say the lines for what step 1 printed, word for word, in this order. Add nothing about timing.

| Step 1 printed | Say |
|---|---|
| `signed_out revoked` | `The plugin's sign-in was removed from this computer.` If step 2 printed `yes`, then: `The plugin now uses the Plexarm token stored on this computer.` Then: `For this session's Plexarm tools to follow, type /mcp, choose plexarm, then Reconnect.` Then: `If you ever chose Authenticate under /mcp, Claude Code may still hold a sign-in of its own for Plexarm, and the Plexarm tools may keep working through it. Signing the plugin out does not end it.` Then: `To end it, disconnect it under Your app connections in Your profile at plexarm.com.` |
| `signed_out unreachable` | `Plexarm could not be reached, so the sign-in was removed from this computer but may still be listed under Your app connections on plexarm.com. If it is, disconnect it there.` If step 2 printed `yes`, then: `The plugin now uses the Plexarm token stored on this computer.` Then: `For this session's Plexarm tools to follow, type /mcp, choose plexarm, then Reconnect.` Then: `If you ever chose Authenticate under /mcp, Claude Code may still hold a sign-in of its own for Plexarm, and the Plexarm tools may keep working through it. Signing the plugin out does not end it.` Then: `To end it, disconnect it under Your app connections in Your profile at plexarm.com.` |
| `absent` | `The plugin is not signed in on this computer.` |
| `none unavailable` | On Windows (step 3): `The plugin is not signed in on this computer.` Anywhere else: `The plugin could not sign out on this computer. Type /plexarm:sign-out to try again.` |
| `none unreadable` | `The plugin could not sign out on this computer.` |
| anything else, nothing, or the command could not run | `The plugin could not sign out on this computer. Type /plexarm:sign-out to try again.` |

On Windows say only the line in the table, and point the user to no other command.

## What not to do

- Do not remove, replace or print a stored token, and do not run any command that reads or deletes
  the credential store yourself. Signing out removes only the plugin's sign-in.
- After a `signed_out` answer, do not run the sign-out again to "make sure". The sign-in is already
  gone from this computer, so a second run only prints `absent`.
- Do not say the sign-in has ended on plexarm.com, or when. The lines above say what is known.
- Do not tell the user that everything is signed out. If they ever signed in through `/mcp`,
  Claude Code keeps its own sign-in, which this skill cannot end, and the tools may keep working
  through it.
- If the user pastes a token into the chat, tell them it is now in a transcript and should be revoked
  at <https://plexarm.com/me/tokens> and replaced. Do not store it.
