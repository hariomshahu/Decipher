# Public IP Detection Fix

## Issue
The scripts were showing private IP (172.31.10.25) instead of public IP (13.50.233.116) when starting/restarting services.

## Root Cause
The EC2 metadata service query was failing, causing the script to fall back to `hostname -I` which returns the private IP.

## Fix Applied

Updated both `restart_all.sh` and `start_all.sh` to:

1. **Try EC2 Metadata Service First** (primary method)
   ```bash
   curl -s --connect-timeout 2 http://169.254.169.254/latest/meta-data/public-ipv4
   ```

2. **Try Alternative Method** (fallback)
   ```bash
   curl -s --connect-timeout 2 http://checkip.amazonaws.com
   ```

3. **Use Known Public IP** (final fallback)
   ```bash
   PUBLIC_IP="13.50.233.116"
   ```

## Changes Made

### Before:
- Only tried EC2 metadata service
- Fell back to private IP if it failed
- Showed private IP in access URLs

### After:
- Tries multiple methods to get public IP
- Uses known public IP (13.50.233.116) as final fallback
- Always shows public IP in access URLs
- Displays full URL: `http://13.50.233.116:3000/far`

## Usage

Now when you run:
```bash
./restart_all.sh
# or
./start_all.sh
```

You'll see:
```
📍 Access URLs:
   Frontend: http://13.50.233.116:3000
   Backend:  http://13.50.233.116:5000/api/health

   🌐 Full URL: http://13.50.233.116:3000/far
```

## Note

If your public IP changes, you can update it in the scripts by changing:
```bash
PUBLIC_IP="13.50.233.116"
```

Or set it as an environment variable before running:
```bash
export PUBLIC_IP="13.50.233.116"
./restart_all.sh
```













