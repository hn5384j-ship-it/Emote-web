#!/data/data/com.termux/files/usr/bin/bash
# Jihad Emote — local server starter (Termux / Linux)
cd "$(dirname "$0")" || exit 1
PORT="${JIHAD_PORT:-8787}"
HOST="${JIHAD_HOST:-127.0.0.1}"
echo "Starting Jihad Emote at http://${HOST}:${PORT}/"
exec python3 app.py
