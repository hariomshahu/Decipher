#!/bin/bash
# Fix frontend to be accessible via public IP

echo "=========================================="
echo "🔧 Fixing Frontend External Access"
echo "=========================================="

cd /home/ec2-user/frontend

# Get public IP
PUBLIC_IP=$(curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null)
if [ -z "$PUBLIC_IP" ]; then
    PUBLIC_IP=$(hostname -I | awk '{print $1}')
    echo "⚠️  No public IP found, using private IP: $PUBLIC_IP"
    echo "   Update .env manually with your public IP when available"
else
    echo "✅ Found public IP: $PUBLIC_IP"
fi

# Update .env file
echo ""
echo "📝 Updating .env file..."
if [ -n "$PUBLIC_IP" ] && [ "$PUBLIC_IP" != "" ]; then
    # Update or create .env
    if grep -q "VITE_API_URL" .env 2>/dev/null; then
        sed -i "s|VITE_API_URL=.*|VITE_API_URL=http://${PUBLIC_IP}:5000|g" .env
    else
        echo "VITE_API_URL=http://${PUBLIC_IP}:5000" >> .env
    fi
    echo "✅ Updated VITE_API_URL to http://${PUBLIC_IP}:5000"
else
    echo "⚠️  Could not determine public IP. Please update .env manually:"
    echo "   VITE_API_URL=http://YOUR_PUBLIC_IP:5000"
fi

# Stop existing frontend
echo ""
echo "🛑 Stopping existing frontend..."
pkill -f "vite|node.*dev" 2>/dev/null
sleep 2

# Start frontend with external access
echo ""
echo "🚀 Starting frontend on 0.0.0.0:3000..."
cd /home/ec2-user/frontend
nohup npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &

sleep 5

# Check if it's running
if ss -tlnp 2>/dev/null | grep -q ":3000"; then
    echo "✅ Frontend is running!"
    echo ""
    echo "🌐 Access URLs:"
    if [ -n "$PUBLIC_IP" ] && [ "$PUBLIC_IP" != "" ]; then
        echo "   Frontend: http://${PUBLIC_IP}:3000"
        echo "   Backend API: http://${PUBLIC_IP}:5000"
    else
        PRIVATE_IP=$(hostname -I | awk '{print $1}')
        echo "   Frontend: http://${PRIVATE_IP}:3000"
        echo "   Backend API: http://${PRIVATE_IP}:5000"
        echo ""
        echo "   ⚠️  Update with your public IP when available"
    fi
    echo ""
    echo "📋 Check logs: tail -f /home/ec2-user/frontend/frontend.log"
else
    echo "❌ Frontend failed to start. Check logs:"
    echo "   tail -20 /home/ec2-user/frontend/frontend.log"
fi

echo ""
echo "=========================================="
