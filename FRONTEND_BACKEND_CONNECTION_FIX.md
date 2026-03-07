# Fix Frontend-Backend Connection Issue

## Problem
When accessing frontend via public IP, it can't connect to backend because:
1. `.env` file has wrong/invalid API URL
2. Frontend is trying to connect to `localhost:5000` instead of `PUBLIC_IP:5000`

## Quick Fix

### Option 1: Automated Script (Recommended)
```bash
/home/ec2-user/fix_frontend_backend_connection.sh
```

This script will:
- Detect or ask for your public IP
- Update `.env` file with correct API URL
- Restart frontend if running

### Option 2: Manual Fix

**Step 1: Get your public IP**
```bash
curl http://169.254.169.254/latest/meta-data/public-ipv4
```
Or check AWS Console → EC2 → Your Instance → Networking

**Step 2: Update .env file**
```bash
cd /home/ec2-user/frontend
echo "VITE_API_URL=http://YOUR_PUBLIC_IP:5000" > .env
```

Replace `YOUR_PUBLIC_IP` with your actual public IP.

**Step 3: Restart frontend**
```bash
# Stop frontend
pkill -f "vite|node.*dev"

# Start frontend
cd /home/ec2-user/frontend
npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
```

## Verify Fix

**Check .env file:**
```bash
cat /home/ec2-user/frontend/.env
```
Should show: `VITE_API_URL=http://YOUR_PUBLIC_IP:5000`

**Test backend is accessible:**
```bash
curl http://YOUR_PUBLIC_IP:5000/api/health
```

**Check browser console:**
1. Open frontend in browser: `http://YOUR_PUBLIC_IP:3000`
2. Press F12 to open Developer Tools
3. Go to Console tab
4. Look for any CORS or connection errors
5. Go to Network tab
6. Try using the app and check if API calls are going to the correct URL

## Common Issues

### Issue 1: CORS Errors
**Symptom:** Browser console shows CORS errors

**Solution:** Backend already has CORS configured. If still seeing errors:
1. Check backend is running: `./check_status.sh`
2. Verify backend CORS config in `app.py`
3. Clear browser cache and reload

### Issue 2: Connection Refused
**Symptom:** "Failed to connect" or "Connection refused"

**Solution:**
1. Verify backend is running: `curl http://localhost:5000/api/health`
2. Check Security Group allows port 5000
3. Verify backend is listening on 0.0.0.0: `ss -tlnp | grep 5000`

### Issue 3: Wrong API URL in Browser
**Symptom:** Network tab shows requests to `localhost:5000` instead of public IP

**Solution:**
1. Update `.env` file (see above)
2. **Important:** Restart frontend after changing `.env`
3. Clear browser cache (Ctrl+Shift+R or Cmd+Shift+R)
4. Hard refresh the page

### Issue 4: .env Changes Not Applied
**Symptom:** Changed .env but frontend still uses old URL

**Solution:**
- Vite requires restart after .env changes
- Stop and restart frontend:
  ```bash
  pkill -f vite
  cd /home/ec2-user/frontend
  npm run dev -- --host 0.0.0.0 --port 3000
  ```

## Dynamic API URL (Advanced)

If you want the frontend to automatically detect the correct API URL:

**Option A: Use window.location (for same domain)**
```javascript
const API_BASE_URL = import.meta.env.VITE_API_URL || 
  `${window.location.protocol}//${window.location.hostname}:5000`;
```

**Option B: Use relative URLs (if behind reverse proxy)**
```javascript
const API_BASE_URL = import.meta.env.VITE_API_URL || '/api';
```

## Testing

After fixing, test the connection:

1. **Open frontend:** `http://YOUR_PUBLIC_IP:3000`
2. **Open browser console (F12)**
3. **Try using the app** (send a chat message, analyze document, etc.)
4. **Check Network tab:**
   - API calls should go to `http://YOUR_PUBLIC_IP:5000/api/...`
   - Not `http://localhost:5000/api/...`
5. **Check for errors** in Console tab

## Summary

The key issue is that `.env` file must have the correct public IP:
```
VITE_API_URL=http://YOUR_PUBLIC_IP:5000
```

After updating `.env`, **always restart the frontend** for changes to take effect.
