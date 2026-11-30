#!/bin/sh
set -eu

KEY_DIR=/app/backend/keys
cd /app/backend

PRIVATE_KEY_PATH="${JWT_PRIVATE_KEY_PATH:-$KEY_DIR/jwt_private.pem}"
PUBLIC_KEY_PATH="${JWT_PUBLIC_KEY_PATH:-$KEY_DIR/jwt_public.pem}"

# Generate a local key pair only when no external key paths were supplied.
# Production deployments should mount a persistent key pair or use a secret store.
if [ ! -s "$PRIVATE_KEY_PATH" ] || [ ! -s "$PUBLIC_KEY_PATH" ]; then
    if [ -n "${JWT_PRIVATE_KEY_PATH:-}" ] || [ -n "${JWT_PUBLIC_KEY_PATH:-}" ]; then
        echo "Configured JWT key files were not found." >&2
        exit 1
    fi
    python /app/backend/generate_keys.py
fi

mkdir -p "${LOG_ROOT:-/tmp/regalytics-logs}"

uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers &
backend_pid=$!

nginx -t
nginx -g 'daemon off;' &
nginx_pid=$!

cleanup() {
    kill "$backend_pid" "$nginx_pid" 2>/dev/null || true
}

trap cleanup INT TERM QUIT

status=0
while kill -0 "$backend_pid" 2>/dev/null && kill -0 "$nginx_pid" 2>/dev/null; do
    sleep 1
done

if ! kill -0 "$backend_pid" 2>/dev/null || ! kill -0 "$nginx_pid" 2>/dev/null; then
    status=1
fi

cleanup
wait "$backend_pid" 2>/dev/null || true
wait "$nginx_pid" 2>/dev/null || true
exit "$status"
