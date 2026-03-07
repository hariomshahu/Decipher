#!/bin/bash
echo "=========================================="
echo "🔧 Fix Frontend-Backend Connection"
echo "=========================================="
echo ""
echo "Enter your PUBLIC IP address:"
read -p "Public IP: " PUBLIC_IP

if [ -z "$PUBLIC_IP" ]; then
    echo "❌ No IP provided. Exiting."
    exit 1
fi

echo ""
echo "📝 Updating .env file..."
cd /home/ec2-user/frontend
echo "VITE_API_URL=http://${PUBLIC_IP}:5000" > .env
echo "✅ Updated:"
cat .env

echo ""
echo "🔄 Restarting frontend..."
pkill -f "vite|node.*dev" 2>/dev/null
sleep 2
cd /home/ec2-user/frontend
nohup npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
sleep 3

echo ""
echo "✅ Done! Frontend should now connect to backend."
echo ""
echo "🌐 Access: http://${PUBLIC_IP}:3000"
echo "📋 Check logs: tail -f /home/ec2-user/frontend/frontend.log"
echo "=========================================="
