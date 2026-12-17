#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/pharmRadar}"
export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
  echo "Error: uv not found in PATH ($PATH)." >&2
  exit 1
fi

cd "$APP_DIR/backend"
uv sync --frozen --no-dev
uv run alembic upgrade head
sudo -n systemctl restart pharmradar-backend

for i in $(seq 1 15); do
  if curl -fsS -A "Mozilla/5.0" http://127.0.0.1:8000/health >/dev/null; then
    echo "Backend healthy after restart (attempt $i)."
    exit 0
  fi
  sleep 1
done

echo "Error: Backend failed health check after restart." >&2
sudo -n systemctl status pharmradar-backend --no-pager || true
exit 1
