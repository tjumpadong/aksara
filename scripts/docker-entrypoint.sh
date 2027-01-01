#!/bin/sh
set -eu

if [ "${AKSARA_RUN_MIGRATIONS:-false}" = "true" ]; then
    python -m aksara.repositories.migrate
fi

exec "$@"
