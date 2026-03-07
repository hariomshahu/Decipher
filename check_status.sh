#!/bin/bash
# Check Status of Backend and Frontend

echo "=========================================="
echo "📊 FAR Compliance Agent Status"
echo "=========================================="

# Get IPs
PRIVATE_IP=$(hostname -I | awk '{print $1}')
PUBLIC_IP=$(curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null)

echo ""
echo "📍 Network Information:"
echo "   Private IP: $PRIVATE_IP"
if [ -n "$PUBLIC_IP" ]; then
    echo "   Public IP:  $PUBLIC_IP"
else
    echo "   Public IP:  Not available (check AWS Console)"
fi
echo ""

# Check Backend
echo "🔧 Backend Status:"
if pgrep -f "python.*app.py" > /dev/null; then
    BACKEND_PID=$(pgrep -f "python.*app.py" | head -1)
    echo "   ✅ Running (PID: $BACKEND_PID)"
    
    # Check if port is listening
    if ss -tlnp 2>/dev/null | grep -q ":5000"; then
        echo "   ✅ Port 5000 is listening"
        if [ -n "$PUBLIC_IP" ]; then
            echo "   🌐 http://${PUBLIC_IP}:5000/api/health"
        else
            echo "   🌐 http://${PRIVATE_IP}:5000/api/health"
        fi
    else
        echo "   ⚠️  Port 5000 not listening"
    fi
else
    echo "   ❌ Not running"
fi
echo ""

# Check Frontend
echo "🎨 Frontend Status:"
if pgrep -f "vite|node.*dev" > /dev/null; then
    FRONTEND_PID=$(pgrep -f "vite|node.*dev" | head -1)
    echo "   ✅ Running (PID: $FRONTEND_PID)"
    
    # Check if port is listening
    if ss -tlnp 2>/dev/null | grep -q ":3000"; then
        echo "   ✅ Port 3000 is listening"
        if [ -n "$PUBLIC_IP" ]; then
            echo "   🌐 http://${PUBLIC_IP}:3000"
        else
            echo "   🌐 http://${PRIVATE_IP}:3000"
        fi
    else
        echo "   ⚠️  Port 3000 not listening"
    fi
else
    echo "   ❌ Not running"
fi
echo ""

# Check .env
echo "⚙️  Frontend Configuration:"
if [ -f "/home/ec2-user/frontend/.env" ]; then
    API_URL=$(grep "VITE_API_URL" /home/ec2-user/frontend/.env 2>/dev/null | cut -d'=' -f2)
    if [ -n "$API_URL" ]; then
        echo "   VITE_API_URL: $API_URL"
    else
        echo "   ⚠️  VITE_API_URL not set in .env"
    fi
else
    echo "   ⚠️  .env file not found"
fi
echo ""

# Quick test
echo "🧪 Quick Health Check:"
if curl -s http://localhost:5000/api/health > /dev/null 2>&1; then
    echo "   ✅ Backend responding"
else
    echo "   ❌ Backend not responding"
fi

if curl -s http://localhost:3000 > /dev/null 2>&1; then
    echo "   ✅ Frontend responding"
else
    echo "   ❌ Frontend not responding"
fi
echo ""

echo "=========================================="
