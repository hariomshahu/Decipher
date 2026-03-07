#!/bin/bash
# Start Both Backend and Frontend

echo "=========================================="
echo "🚀 Starting FAR Compliance Agent"
echo "   (Backend + Frontend)"
echo "=========================================="

# Start backend in background
echo ""
echo "1️⃣  Starting Backend..."
cd /home/ec2-user/backend
source /home/ec2-user/venv/bin/activate 2>/dev/null
nohup python3 -u app.py > backend.log 2>&1 &
BACKEND_PID=$!
echo "   ✅ Backend started (PID: $BACKEND_PID)"
echo "   📋 Logs: tail -f /home/ec2-user/backend/backend.log"

# Wait a bit for backend to start
sleep 3

# Start frontend in background
echo ""
echo "2️⃣  Starting Frontend..."
cd /home/ec2-user/frontend

# Update .env with public IP
# Try multiple methods to get public IP
PUBLIC_IP=$(curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null)
if [ -z "$PUBLIC_IP" ] || [ "$PUBLIC_IP" = "" ]; then
    # Try alternative method or use known public IP
    PUBLIC_IP=$(curl -s --connect-timeout 2 http://checkip.amazonaws.com 2>/dev/null | tr -d '\n')
    if [ -z "$PUBLIC_IP" ] || [ "$PUBLIC_IP" = "" ]; then
        # Use known public IP if metadata service unavailable
        PUBLIC_IP="13.50.233.116"
        echo "   ⚠️  Using configured public IP: $PUBLIC_IP"
    fi
fi

if [ -f ".env" ]; then
    sed -i "s|VITE_API_URL=.*|VITE_API_URL=http://${PUBLIC_IP}:5000|g" .env 2>/dev/null || echo "VITE_API_URL=http://${PUBLIC_IP}:5000" > .env
else
    echo "VITE_API_URL=http://${PUBLIC_IP}:5000" > .env
fi
echo "   ✅ Updated .env with public IP: $PUBLIC_IP"

nohup npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
FRONTEND_PID=$!
echo "   ✅ Frontend started (PID: $FRONTEND_PID)"
echo "   📋 Logs: tail -f /home/ec2-user/frontend/frontend.log"

# Wait for services to start
sleep 5

# Display status
echo ""
echo "=========================================="
echo "✅ Services Started"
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
echo "🛑 To stop all services:"
echo "   ./stop_all.sh"
echo "   or"
echo "   pkill -f 'python.*app.py' && pkill -f 'vite|node.*dev'"
echo ""
echo "📋 View logs:"
echo "   Backend:  tail -f /home/ec2-user/backend/backend.log"
echo "   Frontend: tail -f /home/ec2-user/frontend/frontend.log"
echo ""
echo "=========================================="
