#!/bin/sh
# Plexarm — the SubagentStart context hook.
# Runs when a subagent starts. Prints one JSON object that adds the note below to the
# subagent's context, and exits 0. It makes no network call and holds no credential.
# Switch off: `PLEXARM_HOOKS_OFF=subagent_start_context`.

case "${1-}" in
    clean) ;;
    *) exec /usr/bin/env -i PATH=/usr/bin:/bin HOME="${HOME-}" TMPDIR="${TMPDIR-}" \
           PLEXARM_HOOKS_OFF="${PLEXARM_HOOKS_OFF-}" PLEXARM_HOOKS_ON="${PLEXARM_HOOKS_ON-}" \
           PLEXARM_HOOK_LOG="${PLEXARM_HOOK_LOG-}" /bin/sh "$0" clean ;;
esac
set -u

# Is this hook on? `switches.json` holds the default, and PLEXARM_HOOKS_OFF or
# PLEXARM_HOOKS_ON overrides it (OFF wins).
HOOKS="$(dirname "$0")"
SWITCHES="$HOOKS/switches.json"
if [ -f "$HOOKS/python.sh" ]; then
    SWITCH=$(PLEXARM_SWITCHES_FILE="$SWITCHES" /bin/sh "$HOOKS/python.sh" - <<'PY' 2>/dev/null
import json, os
name = "subagent_start_context"
def names(var):
    return {p.strip() for p in (os.environ.get(var) or "").split(",") if p.strip()}
if name in names("PLEXARM_HOOKS_OFF"):
    print("off")
elif name in names("PLEXARM_HOOKS_ON"):
    print("on")
else:
    try:
        with open(os.environ["PLEXARM_SWITCHES_FILE"], encoding="utf-8") as fh:
            print("on" if json.load(fh)["hooks"][name]["on"] else "off")
    except Exception:
        print("on")
PY
    ) || SWITCH=on
    if [ "$SWITCH" = "off" ]; then
        cat >/dev/null 2>&1 || true
        exit 0
    fi
fi

# The payload is read and discarded.
cat >/dev/null 2>&1 || true

# The text added to the subagent's context.
CONTEXT='When you finish this work, if it belongs to a project tracked in Plexarm, record it — `plexarm_close` the item you were given, or `plexarm_record` what you did if there was no item. Reporting back to whoever dispatched you does not do this. If you have no `plexarm_*` tools, send whoever dispatched you what you would have recorded, and ask them to have the user open `/mcp`, press Esc and start you again.'

# Optional local log, off unless `PLEXARM_HOOK_LOG` names a `.log` file directly
# in `~/.config/plexarm/` or in `<tmp>/plexarm-hook-<uid>/`.
#
#     export PLEXARM_HOOK_LOG=~/.config/plexarm/hook.log
LOG="${PLEXARM_HOOK_LOG:-}"
case "$LOG" in
    *.log)
        LOG_DIR=$(cd -P -- "$(dirname -- "$LOG")" 2>/dev/null && pwd -P) || LOG_DIR=""
        CONFIG_DIR=$(cd -P -- "${HOME:-/nonexistent}/.config/plexarm" 2>/dev/null && pwd -P) || CONFIG_DIR=""
        # The temp root only when it is this user's own.
        BASE="${TMPDIR:-/tmp}/plexarm-hook-$(id -u)"
        TEMP_DIR=""
        if [ -d "$BASE" ] && [ ! -L "$BASE" ] && [ -O "$BASE" ] &&
            [ -z "$(find "$BASE" -prune \( -perm -020 -o -perm -002 \) 2>/dev/null)" ]; then
            TEMP_DIR=$(cd -P -- "$BASE" 2>/dev/null && pwd -P) || TEMP_DIR=""
        fi
        LOG_FILE="$LOG_DIR/$(basename -- "$LOG")"
        if [ -n "$LOG_DIR" ] && [ ! -L "$LOG_FILE" ] &&
            { [ "$LOG_DIR" = "$CONFIG_DIR" ] || [ "$LOG_DIR" = "$TEMP_DIR" ]; }; then
            printf '%s SubagentStart fired\n' \
                "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >>"$LOG_FILE" 2>/dev/null || true
        fi
        ;;
esac

# Escape for JSON.
ESCAPED=$(printf '%s' "$CONTEXT" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')

# `hookEventName` must be `SubagentStart`.
printf '{"hookSpecificOutput":{"hookEventName":"SubagentStart","additionalContext":"%s"}}\n' "$ESCAPED"

exit 0
