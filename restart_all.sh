#!/bin/bash
# Restart Both Backend and Frontend

echo "=========================================="
echo "🔄 Restarting FAR Compliance Agent"
echo "   (Backend + Frontend)"
echo "=========================================="

# Get the directory where this script is located
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"

# Stop all services first
echo ""
echo "1️⃣  Stopping existing services..."
if pgrep -f "python.*app.py" > /dev/null; then
    pkill -f "python.*app.py"
    sleep 2
    if pgrep -f "python.*app.py" > /dev/null; then
        pkill -9 -f "python.*app.py"
    fi
    echo "   ✅ Backend stopped"
else
    echo "   ℹ️  Backend was not running"
fi

if pgrep -f "vite|node.*dev" > /dev/null; then
    pkill -f "vite|node.*dev"
    sleep 2
    if pgrep -f "vite|node.*dev" > /dev/null; then
        pkill -9 -f "vite|node.*dev"
    fi
    echo "   ✅ Frontend stopped"
else
    echo "   ℹ️  Frontend was not running"
fi

# Wait a moment
sleep 2

# Start all services
echo ""
echo "2️⃣  Starting services..."
cd "$SCRIPT_DIR"

# Start backend
echo ""
echo "   Starting Backend..."
cd /home/ec2-user/backend
source /home/ec2-user/venv/bin/activate 2>/dev/null
nohup python3 -u app.py > backend.log 2>&1 &
BACKEND_PID=$!
echo "   ✅ Backend started (PID: $BACKEND_PID)"

# Wait for backend to initialize
sleep 5

# Start frontend
echo ""
echo "   Starting Frontend..."
cd /home/ec2-user/frontend

# For production: use empty VITE_API_URL so requests go through nginx proxy
# This avoids mixed content (HTTPS page calling HTTP API)
echo "VITE_API_URL=" > .env
echo "   ✅ Set empty API URL for production (nginx proxy)"

# Get public IP for display only
PUBLIC_IP=$(curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || curl -s --connect-timeout 2 http://checkip.amazonaws.com 2>/dev/null || echo "13.50.233.116")

nohup npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
FRONTEND_PID=$!
echo "   ✅ Frontend started (PID: $FRONTEND_PID)"

# Wait for services to start
sleep 5

# Display status
echo ""
echo "=========================================="
echo "✅ Services Restarted"
echo "=========================================="
echo ""
echo "📍 Access URLs:"
echo "   Frontend: http://${PUBLIC_IP}:3000"
echo "   Backend:  http://${PUBLIC_IP}:5000/api/health"
echo ""
echo "   🌐 Full URL: http://${PUBLIC_IP}:3000/far"
echo ""
echo "📊 Process IDs:"
echo "   Backend PID:  $BACKEND_PID"
echo "   Frontend PID: $FRONTEND_PID"
echo ""
echo "📋 View logs:"
echo "   Backend:  tail -f /home/ec2-user/backend/backend.log"
echo "   Frontend: tail -f /home/ec2-user/frontend/frontend.log"
echo ""
echo "=========================================="













