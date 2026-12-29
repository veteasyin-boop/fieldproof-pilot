#!/bin/bash
set -euo pipefail
[[ "${APP_ENV}" == production && "${DEMO}" == 0 ]]
case "$1" in
 api) exec .venv/bin/python -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8010 --no-access-log ;;
 worker) exec .venv/bin/python -m apps.worker.main ;;
 web) cd apps/web; exec /usr/bin/node node_modules/next/dist/bin/next start -H 127.0.0.1 -p 3000 ;;
 *) exit 2 ;;
esac
