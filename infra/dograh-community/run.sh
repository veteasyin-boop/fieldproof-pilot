#!/bin/bash
set -euo pipefail
[[ "$ENABLE_SIGNUP" == false && "$AUTH_PROVIDER" == local && "$DEPLOYMENT_MODE" == oss ]]
case "$1" in
  api) exec venv/bin/python -m uvicorn api.app:app --host 127.0.0.1 --port 18361 --no-access-log ;;
  worker) exec venv/bin/python -m arq api.tasks.arq.WorkerSettings --custom-log-dict api.tasks.arq.LOG_CONFIG ;;
  *) exit 2 ;;
esac
