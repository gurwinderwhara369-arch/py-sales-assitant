#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PORT="${PORT:-8000}"

if [[ -f .env ]]; then
  BASE_URL="$(grep '^BASE_URL=' .env | cut -d= -f2- || true)"
  WEBHOOK_VERIFY_TOKEN="$(grep '^WEBHOOK_VERIFY_TOKEN=' .env | cut -d= -f2- || true)"
else
  BASE_URL="http://localhost:${PORT}"
  WEBHOOK_VERIFY_TOKEN=""
fi

if [[ -z "$BASE_URL" ]]; then
  BASE_URL="http://localhost:${PORT}"
fi

PUBLIC_BASE_URL="$BASE_URL"
if [[ -n "${CODESPACE_NAME:-}" && "$BASE_URL" == *"github.dev" && "$BASE_URL" != *"-8000.app.github.dev" ]]; then
  PUBLIC_BASE_URL="https://${CODESPACE_NAME}-${PORT}.app.github.dev"
fi

if python - <<PY
import socket
port = int("${PORT}")
with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
    sock.settimeout(0.5)
    raise SystemExit(0 if sock.connect_ex(("127.0.0.1", port)) == 0 else 1)
PY
then
  echo "Instagram Cold DM AI Assistant"
  echo "Server already running on port ${PORT}."
  echo "Health:    ${PUBLIC_BASE_URL:-${BASE_URL}}/health"
  echo "Dashboard: ${PUBLIC_BASE_URL:-${BASE_URL}}/dashboard"
  echo "Webhook:   ${PUBLIC_BASE_URL:-${BASE_URL}}/instagram/webhook"
  if [[ -n "$WEBHOOK_VERIFY_TOKEN" ]]; then
    echo "Verify:    ${WEBHOOK_VERIFY_TOKEN}"
  fi
  exit 0
fi

python -m pip install -r requirements.txt >/dev/null

if command -v gh >/dev/null 2>&1 && [[ -n "${CODESPACE_NAME:-}" ]]; then
  gh codespace ports visibility "${PORT}:public" --codespace "$CODESPACE_NAME" >/dev/null 2>&1 || \
    echo "Warning: could not set Codespaces port visibility automatically."
fi

echo "Instagram Cold DM AI Assistant"
echo "Health:    ${PUBLIC_BASE_URL}/health"
echo "Dashboard: ${PUBLIC_BASE_URL}/dashboard"
echo "Webhook:   ${PUBLIC_BASE_URL}/instagram/webhook"
if [[ -n "$WEBHOOK_VERIFY_TOKEN" ]]; then
  echo "Verify:    ${WEBHOOK_VERIFY_TOKEN}"
fi
echo "Server:    http://0.0.0.0:${PORT}"
echo "Starting uvicorn..."

exec uvicorn main:app --host 0.0.0.0 --port "$PORT"
