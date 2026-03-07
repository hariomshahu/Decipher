#!/bin/bash
# Stop Both Backend and Frontend

echo "=========================================="
echo "🛑 Stopping FAR Compliance Agent"
echo "=========================================="

# Stop backend
echo ""
echo "1️⃣  Stopping Backend..."
if pgrep -f "python.*app.py" > /dev/null; then
    pkill -f "python.*app.py"
    sleep 2
    if pgrep -f "python.*app.py" > /dev/null; then
        echo "   ⚠️  Backend still running, force killing..."
        pkill -9 -f "python.*app.py"
    fi
    echo "   ✅ Backend stopped"
else
    echo "   ℹ️  Backend was not running"
fi

# Stop frontend
echo ""
echo "2️⃣  Stopping Frontend..."
if pgrep -f "vite|node.*dev" > /dev/null; then
    pkill -f "vite|node.*dev"
    sleep 2
    if pgrep -f "vite|node.*dev" > /dev/null; then
        echo "   ⚠️  Frontend still running, force killing..."
        pkill -9 -f "vite|node.*dev"
    fi
    echo "   ✅ Frontend stopped"
else
    echo "   ℹ️  Frontend was not running"
fi

echo ""
echo "=========================================="
echo "✅ All services stopped"
echo "=========================================="
