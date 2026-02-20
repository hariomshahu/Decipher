#!/bin/bash
# ==========================================
# Decipher Production Startup Script
# ==========================================
# This script starts all services in production mode:
# 1. Flask Backend (Gunicorn with multiple workers)
# 2. Nginx (serves frontend + proxies API)

set -e

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
BACKEND_DIR="$SCRIPT_DIR/backend"
FRONTEND_DIR="$SCRIPT_DIR/frontend"
VENV_DIR="$SCRIPT_DIR/venv"
LOG_DIR="$SCRIPT_DIR/logs"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo "=========================================="
echo "🚀 Starting Decipher Production Services"
echo "=========================================="

# Create log directory
mkdir -p "$LOG_DIR"

# ==========================================
# 1. Stop existing services
# ==========================================
echo ""
echo "1️⃣  Stopping existing services..."

# Stop Flask/Gunicorn
if pgrep -f "gunicorn.*app:app" > /dev/null 2>&1; then
    pkill -f "gunicorn.*app:app" 2>/dev/null || true
    echo "   ✅ Gunicorn stopped"
elif pgrep -f "python.*app.py" > /dev/null 2>&1; then
    pkill -f "python.*app.py" 2>/dev/null || true
    echo "   ✅ Flask dev server stopped"
else
    echo "   ℹ️  No backend running"
fi

# Stop Vite dev server if running
if pgrep -f "vite" > /dev/null 2>&1; then
    pkill -f "vite" 2>/dev/null || true
    echo "   ✅ Vite dev server stopped"
fi

# Stop Nginx
if pgrep -f "nginx" > /dev/null 2>&1; then
    sudo nginx -s stop 2>/dev/null || sudo pkill nginx 2>/dev/null || true
    echo "   ✅ Nginx stopped"
else
    echo "   ℹ️  Nginx not running"
fi

sleep 2

# ==========================================
# 2. Build frontend
# ==========================================
echo ""
echo "2️⃣  Building frontend for production..."
cd "$FRONTEND_DIR"

# Set empty API URL so requests go through same origin
echo "VITE_API_URL=" > .env

npm run build > "$LOG_DIR/frontend_build.log" 2>&1
if [ $? -eq 0 ]; then
    echo "   ✅ Frontend built successfully"
    # Fix permissions so nginx can access files
    chmod 755 /home/ec2-user
    chmod -R 755 "$FRONTEND_DIR/dist"
    echo "   ✅ Permissions set for nginx"
else
    echo -e "   ${RED}❌ Frontend build failed. Check $LOG_DIR/frontend_build.log${NC}"
    exit 1
fi

# ==========================================
# 3. Start Backend with Gunicorn
# ==========================================
echo ""
echo "3️⃣  Starting backend (Gunicorn)..."
cd "$BACKEND_DIR"
source "$VENV_DIR/bin/activate"

# Check if gunicorn is installed
if ! command -v gunicorn &> /dev/null; then
    echo "   Installing gunicorn..."
    pip install gunicorn > /dev/null 2>&1
fi

# Start Gunicorn with single worker
# Single worker is better for chat/streaming applications with SSE
WORKERS=${GUNICORN_WORKERS:-1}
TIMEOUT=${GUNICORN_TIMEOUT:-300}

# Ensure PYTHONPATH includes backend directory for imports
export PYTHONPATH="$BACKEND_DIR:$PYTHONPATH"

nohup gunicorn \
    --workers $WORKERS \
    --timeout $TIMEOUT \
    --bind 127.0.0.1:5000 \
    --access-logfile "$LOG_DIR/access.log" \
    --error-logfile "$LOG_DIR/error.log" \
    --capture-output \
    app:app > "$LOG_DIR/gunicorn.log" 2>&1 &

BACKEND_PID=$!
sleep 8  # Give more time for Flask to initialize indexes

if curl -s http://127.0.0.1:5000/api/health > /dev/null 2>&1; then
    echo "   ✅ Backend started (Gunicorn PID: $BACKEND_PID)"
else
    echo -e "   ${RED}❌ Backend failed to start. Check $LOG_DIR/gunicorn_error.log${NC}"
    exit 1
fi

# ==========================================
# 4. Configure and start Nginx
# ==========================================
echo ""
echo "4️⃣  Starting Nginx..."

# Copy nginx config
sudo cp "$SCRIPT_DIR/nginx-decipher.conf" /etc/nginx/conf.d/decipher.conf

# Remove default config if it conflicts
sudo rm -f /etc/nginx/conf.d/default.conf 2>/dev/null || true

# Test nginx config
if sudo nginx -t > /dev/null 2>&1; then
    sudo nginx
    sleep 2
    
    if curl -s http://localhost:3000/health > /dev/null 2>&1; then
        echo "   ✅ Nginx started successfully"
    else
        echo -e "   ${YELLOW}⚠️  Nginx started but health check failed${NC}"
    fi
else
    echo -e "   ${RED}❌ Nginx config test failed${NC}"
    sudo nginx -t
    exit 1
fi

# ==========================================
# 5. Verify all services
# ==========================================
echo ""
echo "5️⃣  Verifying services..."

# Check backend
if curl -s http://127.0.0.1:5000/api/health | grep -q "healthy"; then
    echo "   ✅ Backend API: healthy"
else
    echo -e "   ${RED}❌ Backend API: unhealthy${NC}"
fi

# Check frontend via nginx
if curl -s http://localhost:3000 | grep -q "html"; then
    echo "   ✅ Frontend (Nginx): serving"
else
    echo -e "   ${RED}❌ Frontend: not serving${NC}"
fi

# Check API proxy
if curl -s http://localhost:3000/api/health | grep -q "healthy"; then
    echo "   ✅ API Proxy: working"
else
    echo -e "   ${RED}❌ API Proxy: not working${NC}"
fi

# ==========================================
# Summary
# ==========================================
PUBLIC_IP=$(curl -s http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || curl -s http://checkip.amazonaws.com 2>/dev/null || echo "13.50.233.116")

echo ""
echo "=========================================="
echo -e "${GREEN}✅ Production Services Started${NC}"
echo "=========================================="
echo ""
echo "📍 Access URLs:"
echo "   Local:      http://localhost:3000"
echo "   Public:     http://${PUBLIC_IP}:3000"
echo "   CloudFront: https://d1hwm54siqkb6u.cloudfront.net"
echo ""
echo "📊 Service Status:"
echo "   Backend:  Gunicorn ($WORKERS workers) on :5000"
echo "   Frontend: Nginx serving static files on :3000"
echo "   Proxy:    /api/* → Flask backend"
echo ""
echo "📋 Logs:"
echo "   Backend:  $LOG_DIR/gunicorn_error.log"
echo "   Nginx:    /var/log/nginx/decipher_error.log"
echo ""
echo "🛑 To stop: ./stop_production.sh"
echo "=========================================="

