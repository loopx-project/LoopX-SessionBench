#!/bin/sh
set -eu
# The decision capture and hook state live outside the task. Grant write
# access only to those two directories, never the whole profile or log tree.
if [ "$1" = exec ]; then
    shift
    decisions="$LOOPX_WAKE_LOG_DIR/$LOOPX_TURN/decisions"
    set -- exec --add-dir "$decisions" -c 'shell_environment_policy.set.LOOPX_EFFECT_RUNTIME_TRANSPORT="stdio"' "$@"
    if [ -n "${LOOPX_CODEX_CONTEXT_DIR:-}" ]; then
        shift
        set -- exec --add-dir "$LOOPX_CODEX_CONTEXT_DIR" "$@"
    fi
fi
exec "$BUILDER_CODEX" "$@"
