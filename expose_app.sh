#!/bin/bash
echo "=========================================="
echo "FAR Compliance Agent - Exposure Info"
echo "=========================================="

# Get IP addresses
PRIVATE_IP=$(hostname -I | awk '{print $1}')
PUBLIC_IP=$(curl -s http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || echo "Not available (check AWS console)")

echo ""
echo "Private IP: $PRIVATE_IP"
echo "Public IP: $PUBLIC_IP"
echo ""
echo "Backend API:"
echo "  http://${PUBLIC_IP:-$PRIVATE_IP}:5000/api/health"
echo "  http://${PUBLIC_IP:-$PRIVATE_IP}:5000/api/far/v2/health"
echo ""
echo "Frontend (if running):"
echo "  http://${PUBLIC_IP:-$PRIVATE_IP}:3000"
echo ""
echo "Test commands:"
echo "  curl http://${PUBLIC_IP:-$PRIVATE_IP}:5000/api/health"
echo "  curl http://${PUBLIC_IP:-$PRIVATE_IP}:5000/api/far/v2/health"
echo ""
echo "=========================================="
echo "Firewall Status:"
if command -v firewall-cmd &> /dev/null; then
    sudo firewall-cmd --list-all 2>/dev/null | grep -E "ports|5000|3000" || echo "  Ports may need to be opened"
elif command -v ufw &> /dev/null; then
    sudo ufw status 2>/dev/null | grep -E "5000|3000" || echo "  Ports may need to be opened"
else
    echo "  Firewall not detected"
fi
echo ""
echo "Note: If this is an EC2 instance, ensure Security Groups allow inbound traffic on ports 5000 and 3000"
echo "=========================================="
