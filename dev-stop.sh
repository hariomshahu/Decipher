#!/usr/bin/env bash
set -euo pipefail

# Stop all Decipher dev services

echo "Stopping Decipher dev stack..."

# Backend (uvicorn)
pkill -f 'uvicorn app.main:app' 2>/dev/null && echo "  Backend stopped" || echo "  Backend not running"

# Frontend (vite)
pkill -f 'vite.*--port 3001' 2>/dev/null && echo "  Frontend stopped" || echo "  Frontend not running"

# SearXNG container
CONTAINER="decipher-searxng-dev"
if docker ps -q --filter "name=$CONTAINER" 2>/dev/null | grep -q .; then
    docker stop "$CONTAINER" >/dev/null 2>&1
    docker rm "$CONTAINER" >/dev/null 2>&1
    echo "  SearXNG stopped"
else
    echo "  SearXNG not running"
fi

# Free ports as fallback
for port in 8000 3001 8080; do
    pid=$(lsof -ti :"$port" 2>/dev/null || true)
    if [[ -n "$pid" ]]; then
        kill "$pid" 2>/dev/null || true
        echo "  Freed port $port (PID $pid)"
    fi
done

echo "Done."
