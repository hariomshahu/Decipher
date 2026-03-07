# Backend Access Issue - Troubleshooting

## Problem
Frontend cannot connect to backend at `http://13.50.233.116:5000` - getting "Load failed" error.

## Current Status

### Backend Status
✅ Backend is running on `0.0.0.0:5000`
✅ Backend is accessible from localhost
❓ Backend may not be accessible from public IP

### Possible Causes

1. **AWS Security Group** - Port 5000 may not be open for inbound traffic
2. **Network Configuration** - Backend may not be binding to the public IP correctly
3. **Firewall Rules** - System firewall may be blocking port 5000

## Solutions

### 1. Check AWS Security Group
The Security Group for this EC2 instance needs to allow inbound traffic on port 5000:

```bash
# In AWS Console:
# EC2 > Security Groups > [Your Security Group] > Inbound Rules
# Add rule:
#   Type: Custom TCP
#   Port: 5000
#   Source: 0.0.0.0/0 (or specific IPs)
```

### 2. Check System Firewall
```bash
# Check if firewall is blocking port 5000
sudo firewall-cmd --list-ports  # For firewalld
sudo iptables -L -n | grep 5000  # For iptables
```

### 3. Verify Backend is Listening
```bash
# Check what IPs the backend is listening on
sudo netstat -tlnp | grep 5000
# or
sudo ss -tlnp | grep 5000
```

### 4. Test from External Network
Try accessing from your local machine:
```bash
curl http://13.50.233.116:5000/api/health
```

## Quick Fix

If Security Group is the issue:
1. Go to AWS Console
2. EC2 > Instances > [Your Instance] > Security tab
3. Click on Security Group
4. Edit Inbound Rules
5. Add rule: Custom TCP, Port 5000, Source 0.0.0.0/0
6. Save

## Alternative: Use Nginx Reverse Proxy

If direct access doesn't work, consider setting up Nginx as a reverse proxy on port 80/443, which is typically already open.













