#!/bin/sh
# Fail-loud env preflight for the FastAPI container.
#
# config.py/entitlements.py/jwt_verify.py all validate these lazily (on first
# use, not at process start) by design — config.py's own docstring explains
# this is deliberate so the Streamlit UI can render a friendly in-app error
# instead of crashing on import. That lazy behaviour is correct for Streamlit
# and is left untouched. A container has no UI to render an error into, so
# this script is the container-level equivalent: refuse to start rather than
# come up "healthy" and 500 on the first real request.
set -eu

missing=""

require() {
    var_name="$1"
    eval "value=\${$var_name:-}"
    if [ -z "$value" ]; then
        missing="$missing $var_name"
    fi
}

require ANTHROPIC_API_KEY
require NEXT_PUBLIC_SUPABASE_URL
require SUPABASE_DATABASE_PASSWORD

if [ -n "$missing" ]; then
    echo "FATAL: required environment variable(s) not set:$missing" >&2
    echo "Copy .env.example to .env and populate every var listed there before starting this container." >&2
    exit 1
fi

exec "$@"
