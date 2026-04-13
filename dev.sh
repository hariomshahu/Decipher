#!/usr/bin/env bash
set -euo pipefail

# ─────────────────────────────────────────────────
#  Decipher Dev Stack  –  Backend + Frontend + SearXNG
# ─────────────────────────────────────────────────

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend-v2"
SEARXNG_SETTINGS="$ROOT_DIR/searxng/settings.yml"
VENV="$ROOT_DIR/venv/bin/activate"

BACKEND_PORT=8000
FRONTEND_PORT=3001
SEARXNG_PORT=8080

LOG_DIR="$ROOT_DIR/.dev-logs"
mkdir -p "$LOG_DIR"

BACKEND_LOG="$LOG_DIR/backend.log"
FRONTEND_LOG="$LOG_DIR/frontend.log"
SEARXNG_LOG="$LOG_DIR/searxng.log"

SEARXNG_CONTAINER="decipher-searxng-dev"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

cleanup() {
    echo ""
    echo -e "${YELLOW}Shutting down dev stack...${NC}"

    if [[ -n "${BACKEND_PID:-}" ]] && kill -0 "$BACKEND_PID" 2>/dev/null; then
        kill "$BACKEND_PID" 2>/dev/null
        echo -e "  ${GREEN}Backend stopped${NC}"
    fi

    if [[ -n "${FRONTEND_PID:-}" ]] && kill -0 "$FRONTEND_PID" 2>/dev/null; then
        kill "$FRONTEND_PID" 2>/dev/null
        echo -e "  ${GREEN}Frontend stopped${NC}"
    fi

    if docker ps -q --filter "name=$SEARXNG_CONTAINER" 2>/dev/null | grep -q .; then
        docker stop "$SEARXNG_CONTAINER" >/dev/null 2>&1
        echo -e "  ${GREEN}SearXNG stopped${NC}"
    fi

    echo -e "${GREEN}All services stopped.${NC}"
    exit 0
}

trap cleanup SIGINT SIGTERM EXIT

# ── Helpers ──────────────────────────────────────

free_port() {
    local port=$1
    local name=$2
    local pids

    pids=$(lsof -ti :"$port" 2>/dev/null | sort -u || true)
    if [[ -z "$pids" ]]; then
        return 0
    fi

    local pid_list
    pid_list=$(echo "$pids" | tr '\n' ' ' | xargs)
    echo -e "${YELLOW}Port $port ($name) is in use by PID(s): $pid_list${NC}"

    # Check if it is our own SearXNG container
    if docker ps -q --filter "name=$SEARXNG_CONTAINER" 2>/dev/null | grep -q .; then
        echo -e "  Stopping existing $SEARXNG_CONTAINER container..."
        docker stop "$SEARXNG_CONTAINER" >/dev/null 2>&1
        docker rm "$SEARXNG_CONTAINER" >/dev/null 2>&1
        sleep 1
    fi

    # Re-check after container cleanup
    pids=$(lsof -ti :"$port" 2>/dev/null | sort -u || true)
    if [[ -z "$pids" ]]; then
        echo -e "  ${GREEN}Port $port freed.${NC}"
        return 0
    fi

    # Kill each PID individually
    echo -e "  Sending SIGTERM..."
    while IFS= read -r p; do
        [[ -n "$p" ]] && kill "$p" 2>/dev/null || true
    done <<< "$pids"
    sleep 2

    # Force-kill any survivors
    pids=$(lsof -ti :"$port" 2>/dev/null | sort -u || true)
    if [[ -n "$pids" ]]; then
        echo -e "  ${RED}Force-killing remaining processes...${NC}"
        while IFS= read -r p; do
            [[ -n "$p" ]] && kill -9 "$p" 2>/dev/null || true
        done <<< "$pids"
        sleep 1
    fi

    pids=$(lsof -ti :"$port" 2>/dev/null | sort -u || true)
    if [[ -n "$pids" ]]; then
        echo -e "${RED}  FAILED: Port $port still in use. Aborting.${NC}"
        exit 1
    fi

    echo -e "  ${GREEN}Port $port freed.${NC}"
}

wait_for_port() {
    local port=$1
    local name=$2
    local timeout=${3:-30}
    local elapsed=0

    while true; do
        # Try curl first (works reliably with Docker port-forwarding)
        if curl -sf -o /dev/null --connect-timeout 1 "http://localhost:$port/" 2>/dev/null; then
            return 0
        fi
        # Fallback: raw TCP via /dev/tcp or nc
        if (echo >/dev/tcp/localhost/"$port") 2>/dev/null; then
            return 0
        fi
        sleep 1
        elapsed=$((elapsed + 1))
        if [[ $elapsed -ge $timeout ]]; then
            echo -e "${RED}  TIMEOUT: $name did not start on port $port within ${timeout}s${NC}"
            echo -e "${RED}  Check log: $LOG_DIR/${name,,}.log${NC}"
            return 1
        fi
    done
}

wait_for_health() {
    local url=$1
    local name=$2
    local timeout=${3:-30}
    local elapsed=0

    while true; do
        if curl -sf -o /dev/null --connect-timeout 1 "$url" 2>/dev/null; then
            return 0
        fi
        sleep 1
        elapsed=$((elapsed + 1))
        if [[ $elapsed -ge $timeout ]]; then
            echo -e "${RED}  TIMEOUT: $name did not respond at $url within ${timeout}s${NC}"
            return 1
        fi
    done
}

# ── Pre-flight checks ───────────────────────────

echo -e "${CYAN}=========================================${NC}"
echo -e "${CYAN}  Decipher Dev Stack${NC}"
echo -e "${CYAN}=========================================${NC}"
echo ""

echo -e "${CYAN}[1/6] Pre-flight checks...${NC}"

if [[ ! -f "$VENV" ]]; then
    echo -e "${RED}  Python venv not found at $VENV${NC}"
    exit 1
fi

if ! command -v node &>/dev/null; then
    echo -e "${RED}  Node.js not found${NC}"
    exit 1
fi

if ! command -v docker &>/dev/null; then
    echo -e "${RED}  Docker not found${NC}"
    exit 1
fi

if [[ ! -f "$BACKEND_DIR/.env" ]]; then
    echo -e "${RED}  backend/.env not found${NC}"
    exit 1
fi

echo -e "  ${GREEN}All dependencies found.${NC}"

# ── Free ports ───────────────────────────────────

echo ""
echo -e "${CYAN}[2/6] Freeing ports...${NC}"

free_port "$BACKEND_PORT"  "backend"
free_port "$FRONTEND_PORT" "frontend"
free_port "$SEARXNG_PORT"  "searxng"

echo -e "  ${GREEN}Ports $BACKEND_PORT, $FRONTEND_PORT, $SEARXNG_PORT available.${NC}"

# ── Start SearXNG ────────────────────────────────

echo ""
echo -e "${CYAN}[3/6] Starting SearXNG (port $SEARXNG_PORT)...${NC}"

# Remove stale container if it exists (stopped)
if docker ps -aq --filter "name=$SEARXNG_CONTAINER" 2>/dev/null | grep -q .; then
    docker rm -f "$SEARXNG_CONTAINER" >/dev/null 2>&1
fi

docker run -d \
    --name "$SEARXNG_CONTAINER" \
    -p "$SEARXNG_PORT:8080" \
    -v "$SEARXNG_SETTINGS:/etc/searxng/settings.yml:ro" \
    --restart unless-stopped \
    searxng/searxng:latest \
    > "$SEARXNG_LOG" 2>&1

if wait_for_health "http://localhost:$SEARXNG_PORT/healthz" "SearXNG" 30; then
    echo -e "  ${GREEN}SearXNG running on http://localhost:$SEARXNG_PORT${NC}"
else
    echo -e "${YELLOW}  SearXNG may still be starting — docker logs $SEARXNG_CONTAINER${NC}"
fi

# ── Start Backend ────────────────────────────────

echo ""
echo -e "${CYAN}[4/6] Starting Backend (port $BACKEND_PORT)...${NC}"

# shellcheck disable=SC1090
source "$VENV"

export SEARXNG_URL="http://localhost:$SEARXNG_PORT"
export USE_AGENT_CHAT=true
export PYTHONPATH="$BACKEND_DIR"

cd "$BACKEND_DIR"
uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "$BACKEND_PORT" \
    --reload \
    > "$BACKEND_LOG" 2>&1 &
BACKEND_PID=$!
cd "$ROOT_DIR"

if wait_for_health "http://localhost:$BACKEND_PORT/api/health" "Backend" 30; then
    echo -e "  ${GREEN}Backend running on http://localhost:$BACKEND_PORT  (PID $BACKEND_PID)${NC}"
else
    echo -e "${YELLOW}  Backend may still be starting — check $BACKEND_LOG${NC}"
fi

# ── Start Frontend ───────────────────────────────

echo ""
echo -e "${CYAN}[5/6] Starting Frontend (port $FRONTEND_PORT)...${NC}"

cd "$FRONTEND_DIR"
npx vite --host 0.0.0.0 --port "$FRONTEND_PORT" \
    > "$FRONTEND_LOG" 2>&1 &
FRONTEND_PID=$!
cd "$ROOT_DIR"

if wait_for_port "$FRONTEND_PORT" "Frontend" 20; then
    echo -e "  ${GREEN}Frontend running on http://localhost:$FRONTEND_PORT  (PID $FRONTEND_PID)${NC}"
else
    echo -e "${YELLOW}  Frontend may still be starting — check $FRONTEND_LOG${NC}"
fi

# ── Summary ──────────────────────────────────────

PUBLIC_IP=$(curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || true)
if [[ -z "$PUBLIC_IP" ]]; then
    PUBLIC_IP=$(curl -s --connect-timeout 2 http://checkip.amazonaws.com 2>/dev/null | tr -d '\n' || true)
fi
PUBLIC_IP="${PUBLIC_IP:-localhost}"

echo ""
echo -e "${CYAN}=========================================${NC}"
echo -e "${GREEN}  Dev Stack Running${NC}"
echo -e "${CYAN}=========================================${NC}"
echo ""
echo -e "  Frontend:  ${GREEN}http://$PUBLIC_IP:$FRONTEND_PORT${NC}"
echo -e "  Backend:   ${GREEN}http://$PUBLIC_IP:$BACKEND_PORT/api/health${NC}"
echo -e "  SearXNG:   ${GREEN}http://localhost:$SEARXNG_PORT${NC}"
echo ""
echo -e "  Logs:"
echo -e "    Backend:   tail -f $BACKEND_LOG"
echo -e "    Frontend:  tail -f $FRONTEND_LOG"
echo -e "    SearXNG:   docker logs -f $SEARXNG_CONTAINER"
echo ""
echo -e "  ${YELLOW}Press Ctrl+C to stop all services${NC}"
echo ""

# ── Keep alive & tail logs ───────────────────────

tail -f "$BACKEND_LOG" "$FRONTEND_LOG" 2>/dev/null &
TAIL_PID=$!

wait "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
kill "$TAIL_PID" 2>/dev/null || true
