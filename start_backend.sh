#!/bin/bash
# Start Backend Server

echo "=========================================="
echo "🚀 Starting FAR Compliance Agent Backend"
echo "=========================================="

cd /home/ec2-user/backend

# Activate virtual environment
if [ -d "/home/ec2-user/venv" ]; then
    source /home/ec2-user/venv/bin/activate
    echo "✅ Virtual environment activated"
else
    echo "⚠️  Virtual environment not found at /home/ec2-user/venv"
fi

# Check if already running
if pgrep -f "python.*app.py" > /dev/null; then
    echo "⚠️  Backend is already running. Stopping it first..."
    pkill -f "python.*app.py"
    sleep 2
fi

# Get IP for display
PUBLIC_IP=$(curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || hostname -I | awk '{print $1}')

echo ""
echo "📍 Server will be accessible at:"
echo "   http://0.0.0.0:5000 (all interfaces)"
echo "   http://localhost:5000 (local)"
if [ -n "$PUBLIC_IP" ] && [ "$PUBLIC_IP" != "Not available" ]; then
    echo "   http://${PUBLIC_IP}:5000 (public IP)"
fi
echo ""
echo "📋 Logs: tail -f /home/ec2-user/backend/backend.log"
echo "🛑 Stop: pkill -f 'python.*app.py'"
echo ""
echo "Starting backend..."
echo "=========================================="
echo ""

# Start backend
python3 -u app.py 2>&1 | tee backend.log
