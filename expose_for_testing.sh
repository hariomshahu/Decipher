#!/bin/bash
# Script to expose FAR Compliance Agent for external testing

echo "=========================================="
echo "🔓 Exposing FAR Compliance Agent"
echo "=========================================="
echo ""

# Get network info
PRIVATE_IP=$(hostname -I | awk '{print $1}')
PUBLIC_IP=$(curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null)

echo "📍 Network Information:"
echo "   Private IP: $PRIVATE_IP"
if [ -n "$PUBLIC_IP" ]; then
    echo "   Public IP: $PUBLIC_IP"
else
    echo "   Public IP: Not available (check AWS EC2 console for Elastic IP)"
fi
echo ""

# Check if app is running
if curl -s http://localhost:5000/api/health > /dev/null 2>&1; then
    echo "✅ Backend is running on port 5000"
else
    echo "❌ Backend is NOT running. Starting it..."
    cd /home/ec2-user/backend
    source /home/ec2-user/venv/bin/activate
    nohup python3 -u app.py > backend.log 2>&1 &
    sleep 3
    echo "✅ Backend started"
fi
echo ""

# Check firewall
echo "🔥 Firewall Configuration:"
if command -v firewall-cmd &> /dev/null; then
    echo "   Using firewalld"
    if sudo firewall-cmd --list-ports 2>/dev/null | grep -q "5000"; then
        echo "   ✅ Port 5000 is open"
    else
        echo "   ⚠️  Port 5000 needs to be opened"
        echo "   Run: sudo firewall-cmd --permanent --add-port=5000/tcp && sudo firewall-cmd --reload"
    fi
    if sudo firewall-cmd --list-ports 2>/dev/null | grep -q "3000"; then
        echo "   ✅ Port 3000 is open"
    else
        echo "   ⚠️  Port 3000 needs to be opened (for frontend)"
        echo "   Run: sudo firewall-cmd --permanent --add-port=3000/tcp && sudo firewall-cmd --reload"
    fi
elif command -v ufw &> /dev/null; then
    echo "   Using ufw"
    if sudo ufw status 2>/dev/null | grep -q "5000"; then
        echo "   ✅ Port 5000 is open"
    else
        echo "   ⚠️  Port 5000 needs to be opened"
        echo "   Run: sudo ufw allow 5000/tcp"
    fi
    if sudo ufw status 2>/dev/null | grep -q "3000"; then
        echo "   ✅ Port 3000 is open"
    else
        echo "   ⚠️  Port 3000 needs to be opened (for frontend)"
        echo "   Run: sudo ufw allow 3000/tcp"
    fi
else
    echo "   No firewall detected (may be managed by AWS Security Groups)"
fi
echo ""

# Display access URLs
echo "🌐 Access URLs:"
if [ -n "$PUBLIC_IP" ]; then
    echo ""
    echo "   Backend API:"
    echo "   http://$PUBLIC_IP:5000/api/health"
    echo "   http://$PUBLIC_IP:5000/api/far/v2/health"
    echo ""
    echo "   Frontend (if running):"
    echo "   http://$PUBLIC_IP:3000"
    echo ""
    echo "   Test from external machine:"
    echo "   curl http://$PUBLIC_IP:5000/api/health"
else
    echo ""
    echo "   ⚠️  No public IP detected. This appears to be a private EC2 instance."
    echo "   Options:"
    echo "   1. Assign an Elastic IP in AWS Console"
    echo "   2. Use AWS Systems Manager Session Manager for port forwarding"
    echo "   3. Access via VPN or bastion host"
    echo ""
    echo "   For local network access:"
    echo "   http://$PRIVATE_IP:5000/api/health"
fi
echo ""

# AWS Security Group reminder
echo "☁️  AWS Security Group Configuration:"
echo "   If this is an EC2 instance, ensure your Security Group allows:"
echo "   - Inbound TCP port 5000 from 0.0.0.0/0 (or your IP)"
echo "   - Inbound TCP port 3000 from 0.0.0.0/0 (for frontend)"
echo ""
echo "   Steps:"
echo "   1. Go to AWS Console → EC2 → Instances"
echo "   2. Select your instance → Security tab"
echo "   3. Click Security Group → Edit Inbound Rules"
echo "   4. Add rules for ports 5000 and 3000"
echo ""

echo "=========================================="
echo "✅ Configuration Complete!"
echo "=========================================="
