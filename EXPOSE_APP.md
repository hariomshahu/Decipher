# Exposing Flask App for External Testing

## Current Configuration

- **Backend Port:** 5000
- **Frontend Port:** 3000 (if running)
- **Backend Host:** 0.0.0.0 (already configured for external access)

## Steps to Expose the App

### 1. Check if App is Running
```bash
ps aux | grep python | grep app.py
curl http://localhost:5000/api/health
```

### 2. Get Your VM's IP Address
```bash
# Private IP
hostname -I

# Public IP (if EC2)
curl http://169.254.169.254/latest/meta-data/public-ipv4
```

### 3. Configure Firewall (if needed)

**For firewalld (RHEL/CentOS/Amazon Linux):**
```bash
sudo firewall-cmd --permanent --add-port=5000/tcp
sudo firewall-cmd --permanent --add-port=3000/tcp
sudo firewall-cmd --reload
```

**For ufw (Ubuntu):**
```bash
sudo ufw allow 5000/tcp
sudo ufw allow 3000/tcp
sudo ufw status
```

### 4. AWS Security Group (if EC2)

If this is an EC2 instance, you need to:
1. Go to AWS Console → EC2 → Security Groups
2. Select your instance's security group
3. Add Inbound Rules:
   - Type: Custom TCP
   - Port: 5000
   - Source: 0.0.0.0/0 (or your IP for security)
   - Type: Custom TCP
   - Port: 3000
   - Source: 0.0.0.0/0

### 5. Access the App

**Backend API:**
```
http://YOUR_PUBLIC_IP:5000/api/health
http://YOUR_PUBLIC_IP:5000/api/far/v2/health
```

**Frontend (if running):**
```
http://YOUR_PUBLIC_IP:3000
```

### 6. Test from External Machine

```bash
# Test backend
curl http://YOUR_PUBLIC_IP:5000/api/health

# Test FAR agent
curl http://YOUR_PUBLIC_IP:5000/api/far/v2/health
```

## Quick Start Script

Run this to expose the app:

```bash
#!/bin/bash
# Get public IP
PUBLIC_IP=$(curl -s http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || hostname -I | awk '{print $1}')

echo "=========================================="
echo "App Exposure Information"
echo "=========================================="
echo "Backend URL: http://${PUBLIC_IP}:5000"
echo "Frontend URL: http://${PUBLIC_IP}:3000"
echo ""
echo "Test Backend: curl http://${PUBLIC_IP}:5000/api/health"
echo "Test FAR v2: curl http://${PUBLIC_IP}:5000/api/far/v2/health"
echo "=========================================="
```

## Security Notes

⚠️ **Important:** Exposing on 0.0.0.0 makes it accessible from anywhere. For production:
- Use a reverse proxy (nginx/Apache)
- Enable HTTPS/SSL
- Use authentication
- Restrict access via security groups/firewall
- Consider using a VPN or bastion host

## Troubleshooting

1. **Can't access from outside:**
   - Check firewall: `sudo firewall-cmd --list-all` or `sudo ufw status`
   - Check security groups (if EC2)
   - Verify app is running: `ps aux | grep app.py`
   - Check logs: `tail -f /home/ec2-user/backend/backend.log`

2. **Connection refused:**
   - Ensure app is running on 0.0.0.0 (not 127.0.0.1)
   - Check if port is open: `sudo netstat -tlnp | grep 5000`

3. **CORS errors:**
   - Backend already has CORS configured for `/api/*`
   - If issues, check `app.py` CORS settings
