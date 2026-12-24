#!/bin/sh
set -eu
# The local sandbox permits stdio, not a loopback runtime server.
if [ "$1" = exec ]; then
    shift
    set -- exec -c 'shell_environment_policy.set.LOOPX_EFFECT_RUNTIME_TRANSPORT="stdio"' "$@"
    if [ "${LOOPX_TASK_STAGE:-execute}" = execute ] && [ "${LOOPX_EXECUTION_MODE:-}" = heartbeat ]; then
        shift
        set -- exec --add-dir "$LOOPX_WAKE_LOG_DIR/$LOOPX_TURN/decisions" "$@"
        if [ -n "${LOOPX_CODEX_CONTEXT_DIR:-}" ]; then
            shift
            set -- exec --add-dir "$LOOPX_CODEX_CONTEXT_DIR" "$@"
        fi
    fi
fi
exec "$BUILDER_CODEX" "$@"
