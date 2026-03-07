# Frontend External Access - Fixed! ✅

## Current Status

✅ **Frontend is running on `0.0.0.0:3000`** - accessible from external IPs
✅ **Backend is running on `0.0.0.0:5000`** - accessible from external IPs
✅ **Vite config updated** - configured to listen on all interfaces
✅ **File watcher limit increased** - fixed ENOSPC error

## Access URLs

### Get Your Public IP

**Option 1: From VM**
```bash
curl http://169.254.169.254/latest/meta-data/public-ipv4
```

**Option 2: AWS Console**
- Go to EC2 → Instances → Select your instance
- Check "Networking" tab → "Public IPv4 address"

### Access the Application

Once you have your public IP (let's call it `YOUR_PUBLIC_IP`):

**Frontend:**
```
http://YOUR_PUBLIC_IP:3000
```

**Backend API:**
```
http://YOUR_PUBLIC_IP:5000/api/health
http://YOUR_PUBLIC_IP:5000/api/far/v2/health
```

## Important: Update .env File

The frontend `.env` file currently uses the private IP. Update it with your public IP:

```bash
cd /home/ec2-user/frontend
# Replace YOUR_PUBLIC_IP with your actual public IP
echo "VITE_API_URL=http://YOUR_PUBLIC_IP:5000" > .env
```

Or edit manually:
```bash
nano /home/ec2-user/frontend/.env
# Change to: VITE_API_URL=http://YOUR_PUBLIC_IP:5000
```

Then restart the frontend:
```bash
cd /home/ec2-user/frontend
pkill -f vite
npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
```

## AWS Security Group Configuration

Ensure your Security Group allows inbound traffic:

1. **AWS Console → EC2 → Instances**
2. **Select your instance → Security tab**
3. **Click Security Group → Edit Inbound Rules**
4. **Add Rules:**
   - **Type:** Custom TCP
   - **Port:** 3000
   - **Source:** 0.0.0.0/0 (or your specific IP)
   - **Description:** Frontend
   
   - **Type:** Custom TCP  
   - **Port:** 5000
   - **Source:** 0.0.0.0/0 (or your specific IP)
   - **Description:** Backend API

## Quick Test

From an external machine:
```bash
# Test frontend
curl http://YOUR_PUBLIC_IP:3000

# Test backend
curl http://YOUR_PUBLIC_IP:5000/api/health
```

## Troubleshooting

### Frontend not accessible?
1. Check Security Group allows port 3000
2. Verify frontend is running: `ss -tlnp | grep 3000`
3. Check logs: `tail -f /home/ec2-user/frontend/frontend.log`
4. Verify it's listening on 0.0.0.0: `ss -tlnp | grep 3000` should show `0.0.0.0:3000`

### CORS errors?
- Backend already has CORS configured
- Make sure `.env` has correct `VITE_API_URL` with public IP

### API calls failing?
- Update `.env` file with public IP
- Restart frontend after updating `.env`

## Quick Restart Script

```bash
/home/ec2-user/fix_frontend_access.sh
```

This script will:
- Update .env with current IP
- Restart frontend on 0.0.0.0:3000
- Show access URLs
