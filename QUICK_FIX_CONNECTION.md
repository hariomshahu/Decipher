# Quick Fix: Frontend-Backend Connection Error

## Error You're Seeing
```
Error: Failed to execute 'fetch' on 'Window': Failed to parse URL from http://:5000/api/chat/stream
```

This means the `.env` file has an invalid URL with empty host.

## Immediate Fix

### Step 1: Get Your Public IP
Check AWS Console → EC2 → Your Instance → Networking → Public IPv4 address

Or if you know it, use that IP.

### Step 2: Fix .env File
```bash
cd /home/ec2-user/frontend
echo "VITE_API_URL=http://YOUR_PUBLIC_IP:5000" > .env
```

**Replace `YOUR_PUBLIC_IP` with your actual public IP!**

Example:
```bash
echo "VITE_API_URL=http://54.123.45.67:5000" > .env
```

### Step 3: Restart Frontend
```bash
# Stop frontend
pkill -f "vite|node.*dev"

# Start frontend
cd /home/ec2-user/frontend
npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
```

### Step 4: Clear Browser Cache
- Press `Ctrl+Shift+R` (Windows/Linux) or `Cmd+Shift+R` (Mac)
- Or open DevTools (F12) → Right-click refresh button → "Empty Cache and Hard Reload"

## Verify It's Fixed

**Check .env file:**
```bash
cat /home/ec2-user/frontend/.env
```
Should show: `VITE_API_URL=http://YOUR_PUBLIC_IP:5000` (with actual IP)

**Test in browser:**
1. Open: `http://YOUR_PUBLIC_IP:3000`
2. Press F12 → Console tab
3. Try using the app
4. Check Network tab - API calls should go to `http://YOUR_PUBLIC_IP:5000/api/...`

## One-Line Fix (if you know your public IP)
```bash
cd /home/ec2-user/frontend && echo "VITE_API_URL=http://YOUR_PUBLIC_IP:5000" > .env && pkill -f vite && npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
```

## Still Not Working?

1. **Check backend is accessible:**
   ```bash
   curl http://YOUR_PUBLIC_IP:5000/api/health
   ```

2. **Check Security Group:**
   - AWS Console → EC2 → Security Groups
   - Ensure port 5000 is open for inbound traffic

3. **Check browser console:**
   - F12 → Console tab
   - Look for CORS errors or connection errors

4. **View frontend logs:**
   ```bash
   tail -f /home/ec2-user/frontend/frontend.log
   ```
