#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Colab Visual Agent Bot — One-Shot Installer & Live Tunnel Launcher
# Usage in Google Colab cell:
#   !OPENROUTER_API_KEY="sk-or-..." bash -c "$(curl -fsSL https://raw.githubusercontent.com/<USER>/<REPO>/main/install.sh)"
# ==============================================================================

APP_DIR="${APP_DIR:-/content/colab-agent-bot}"
PORT="${PORT:-8765}"
REPO_URL="${REPO_URL:-https://github.com/elmoroloco/colab-agent-bot.git}"
OPENROUTER_MODEL="${OPENROUTER_MODEL:-deepseek/deepseek-chat}"

echo "============================================================"
echo "  Colab Visual Agent Bot (Codex CLI + OpenRouter DeepSeek)"
echo "============================================================"

# Ask for OpenRouter API Key interactively if not already set
if [[ -z "${OPENROUTER_API_KEY:-}" ]]; then
  echo ""
  read -r -s -p "Introduce tu OpenRouter API Key (sk-or-...): " OPENROUTER_API_KEY </dev/tty || true
  echo ""
  export OPENROUTER_API_KEY
fi

# 1. Clone or update repo
if [[ -n "$REPO_URL" && ! -f "$APP_DIR/server.py" ]]; then
  echo "[1/5] Clonando repositorio en $APP_DIR ..."
  git clone --depth 1 "$REPO_URL" "$APP_DIR"
elif [[ -d "$APP_DIR/.git" ]]; then
  echo "[1/5] Actualizando repositorio en $APP_DIR ..."
  git -C "$APP_DIR" pull --ff-only >/dev/null 2>&1 || true
elif [[ -f "./server.py" ]]; then
  APP_DIR="$(pwd)"
fi

cd "$APP_DIR"

# 2. Install Node.js 22 + Codex CLI
echo "[2/5] Verificando Node.js y Codex CLI (@openai/codex)..."
if ! command -v node >/dev/null 2>&1 || [[ "$(node -v | sed 's/v//' | cut -d. -f1)" -lt 20 ]]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - >/dev/null 2>&1 || true
  sudo apt-get install -y -qq nodejs >/dev/null 2>&1 || apt-get install -y -qq nodejs >/dev/null 2>&1
fi
if ! command -v codex >/dev/null 2>&1; then
  npm install -g @openai/codex --silent
fi

# 3. Install Python dependencies + Playwright Chromium
echo "[3/5] Instalando dependencias Python y Chromium (Playwright)..."
pip install -q -r requirements.txt
playwright install chromium >/dev/null 2>&1
playwright install-deps chromium >/dev/null 2>&1 || true

# 4. Prepare tunnel (localhost.run by default to avoid trycloudflare NXDOMAIN/ISP blocks; set TUNNEL=cloudflared to use cloudflared)
TUNNEL="${TUNNEL:-localhostrun}"
echo "[4/5] Preparando túnel público (${TUNNEL})..."
if [[ "$TUNNEL" == "cloudflared" ]] && ! command -v cloudflared >/dev/null 2>&1; then
  curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared
  chmod +x /usr/local/bin/cloudflared
fi

# 5. Start FastAPI server + HTTPS Tunnel and KEEP CELL ALIVE
echo "[5/5] Arrancando servidor en puerto $PORT y túnel público..."
export BOT_WORKDIR="${BOT_WORKDIR:-/content}"
export OPENROUTER_MODEL="$OPENROUTER_MODEL"

uvicorn server:app --host 0.0.0.0 --port "$PORT" > /tmp/agent_bot_server.log 2>&1 &
SERVER_PID=$!

# Wait for local server to be ready
for i in $(seq 1 30); do
  if curl -s "http://127.0.0.1:${PORT}/" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

rm -f /tmp/agent_bot_tunnel.log
if [[ "$TUNNEL" == "cloudflared" ]]; then
  cloudflared tunnel --url "http://127.0.0.1:${PORT}" --no-autoupdate > /tmp/agent_bot_tunnel.log 2>&1 &
  TUNNEL_PID=$!
  URL_REGEX='https://[a-zA-Z0-9.-]+\.trycloudflare\.com'
else
  ssh -o StrictHostKeyChecking=no -o ServerAliveInterval=30 -R "80:127.0.0.1:${PORT}" nokey@localhost.run > /tmp/agent_bot_tunnel.log 2>&1 &
  TUNNEL_PID=$!
  URL_REGEX='https://[a-zA-Z0-9.-]+\.lhr\.life'
fi

cleanup() {
  echo ""
  echo "Cerrando servidor y túnel..."
  kill "$TUNNEL_PID" "$SERVER_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

PUBLIC_URL=""
for i in $(seq 1 30); do
  PUBLIC_URL=$(grep -Eo "$URL_REGEX" /tmp/agent_bot_tunnel.log | head -n 1 || true)
  if [[ -n "$PUBLIC_URL" ]]; then
    break
  fi
  sleep 1
done

# Fallback to localtunnel if primary tunnel didn't return a URL
if [[ -z "$PUBLIC_URL" ]]; then
  echo "Túnel principal sin respuesta, usando localtunnel..."
  kill "$TUNNEL_PID" 2>/dev/null || true
  npx --yes localtunnel --port "$PORT" > /tmp/agent_bot_tunnel.log 2>&1 &
  TUNNEL_PID=$!
  for i in $(seq 1 20); do
    PUBLIC_URL=$(grep -Eo 'https://[a-zA-Z0-9.-]+\.loca\.lt' /tmp/agent_bot_tunnel.log | head -n 1 || true)
    if [[ -n "$PUBLIC_URL" ]]; then
      break
    fi
    sleep 1
  done
fi

echo ""
echo "============================================================"
echo "  BOT ACTIVO — ABRE ESTE LINK EN TU NAVEGADOR:"
echo "  ${PUBLIC_URL:-http://127.0.0.1:${PORT}}"
echo "============================================================"
if [[ "$PUBLIC_URL" == *".loca.lt"* ]]; then
  echo "  (Si localtunnel pide contraseña, usa esta IP: $(curl -s https://api.ipify.org))"
fi
echo "  La celda permanecerá abierta mientras el bot trabaja."
echo "  Pulsa el botón Stop de Colab para detenerlo."
echo "============================================================"
echo ""

# Keep the Colab cell alive and stream server logs
tail -f /tmp/agent_bot_server.log &
TAIL_PID=$!
wait "$SERVER_PID"
kill "$TAIL_PID" 2>/dev/null || true
