#!/bin/bash
# Start Frontend Server

echo "=========================================="
echo "🚀 Starting FAR Compliance Agent Frontend"
echo "=========================================="

cd /home/ec2-user/frontend

# Check if node_modules exists
if [ ! -d "node_modules" ]; then
    echo "📦 Installing dependencies..."
    npm install
fi

# Get public IP for .env
PUBLIC_IP=$(curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null)
if [ -z "$PUBLIC_IP" ]; then
    PUBLIC_IP=$(hostname -I | awk '{print $1}')
    echo "⚠️  Using private IP: $PUBLIC_IP"
    echo "   Update .env manually with public IP when available"
fi

# Update .env with correct API URL
if [ -n "$PUBLIC_IP" ]; then
    if [ -f ".env" ]; then
        # Update existing .env
        if grep -q "VITE_API_URL" .env; then
            sed -i "s|VITE_API_URL=.*|VITE_API_URL=http://${PUBLIC_IP}:5000|g" .env
        else
            echo "VITE_API_URL=http://${PUBLIC_IP}:5000" >> .env
        fi
    else
        echo "VITE_API_URL=http://${PUBLIC_IP}:5000" > .env
    fi
    echo "✅ Updated .env: VITE_API_URL=http://${PUBLIC_IP}:5000"
fi

# Check if already running
if pgrep -f "vite|node.*dev" > /dev/null; then
    echo "⚠️  Frontend is already running. Stopping it first..."
    pkill -f "vite|node.*dev"
    sleep 2
fi

echo ""
echo "📍 Frontend will be accessible at:"
echo "   http://0.0.0.0:3000 (all interfaces)"
echo "   http://localhost:3000 (local)"
if [ -n "$PUBLIC_IP" ] && [ "$PUBLIC_IP" != "Not available" ]; then
    echo "   http://${PUBLIC_IP}:3000 (public IP)"
fi
echo ""
echo "📋 Logs: tail -f /home/ec2-user/frontend/frontend.log"
echo "🛑 Stop: pkill -f 'vite|node.*dev'"
echo ""
echo "Starting frontend..."
echo "=========================================="
echo ""

# Start frontend
npm run dev -- --host 0.0.0.0 --port 3000 2>&1 | tee frontend.log
