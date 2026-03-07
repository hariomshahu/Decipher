#!/bin/bash
# Fix Frontend-Backend Connection Issue

echo "=========================================="
echo "🔧 Fixing Frontend-Backend Connection"
echo "=========================================="

# Get public IP
PUBLIC_IP=$(curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null)

if [ -z "$PUBLIC_IP" ]; then
    echo ""
    echo "⚠️  Could not automatically detect public IP."
    echo "   Please provide your public IP address."
    echo ""
    read -p "Enter your public IP (or press Enter to use private IP): " USER_IP
    
    if [ -n "$USER_IP" ]; then
        PUBLIC_IP="$USER_IP"
    else
        PUBLIC_IP=$(hostname -I | awk '{print $1}')
        echo "   Using private IP: $PUBLIC_IP"
        echo "   ⚠️  This may not work from external networks"
    fi
fi

echo ""
echo "📍 Using IP: $PUBLIC_IP"
echo ""

# Update .env file
cd /home/ec2-user/frontend
echo "📝 Updating .env file..."
echo "VITE_API_URL=http://${PUBLIC_IP}:5000" > .env
echo "✅ Updated .env:"
cat .env
echo ""

# Check if frontend is running
if pgrep -f "vite|node.*dev" > /dev/null; then
    echo "🔄 Restarting frontend to apply changes..."
    pkill -f "vite|node.*dev"
    sleep 2
    
    echo "🚀 Starting frontend..."
    cd /home/ec2-user/frontend
    nohup npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
    sleep 5
    
    if pgrep -f "vite|node.*dev" > /dev/null; then
        echo "✅ Frontend restarted"
    else
        echo "❌ Frontend failed to start. Check logs: tail -20 frontend.log"
    fi
else
    echo "ℹ️  Frontend is not running. Start it with:"
    echo "   cd /home/ec2-user/frontend"
    echo "   npm run dev -- --host 0.0.0.0 --port 3000"
fi

echo ""
echo "=========================================="
echo "✅ Configuration Updated"
echo "=========================================="
echo ""
echo "🌐 Access URLs:"
echo "   Frontend: http://${PUBLIC_IP}:3000"
echo "   Backend:  http://${PUBLIC_IP}:5000"
echo ""
echo "🧪 Test Connection:"
echo "   curl http://${PUBLIC_IP}:5000/api/health"
echo ""
echo "📋 If still having issues:"
echo "   1. Check browser console (F12) for errors"
echo "   2. Verify Security Group allows port 5000"
echo "   3. Check backend is running: ./check_status.sh"
echo "   4. View frontend logs: tail -f /home/ec2-user/frontend/frontend.log"
echo ""
echo "=========================================="
