# How to Run FAR Compliance Agent

## Quick Start

### Option 1: Start Both Services (Recommended)
```bash
cd /home/ec2-user
./start_all.sh
```

This will:
- Start backend on port 5000
- Start frontend on port 3000
- Update .env with correct API URL
- Show you access URLs

### Option 2: Start Services Separately

**Start Backend:**
```bash
cd /home/ec2-user
./start_backend.sh
```

**Start Frontend (in a new terminal):**
```bash
cd /home/ec2-user
./start_frontend.sh
```

### Option 3: Manual Start (For Development)

**Backend:**
```bash
cd /home/ec2-user/backend
source /home/ec2-user/venv/bin/activate
python3 app.py
```

**Frontend (in a new terminal):**
```bash
cd /home/ec2-user/frontend
npm run dev -- --host 0.0.0.0 --port 3000
```

## Stop Services

### Stop All Services
```bash
cd /home/ec2-user
./stop_all.sh
```

### Stop Manually
```bash
# Stop backend
pkill -f "python.*app.py"

# Stop frontend
pkill -f "vite|node.*dev"
```

## Check Status

```bash
cd /home/ec2-user
./check_status.sh
```

This shows:
- Which services are running
- Process IDs
- Port status
- Access URLs
- Configuration status

## Running in Background

### Backend in Background
```bash
cd /home/ec2-user/backend
source /home/ec2-user/venv/bin/activate
nohup python3 -u app.py > backend.log 2>&1 &
```

### Frontend in Background
```bash
cd /home/ec2-user/frontend
nohup npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
```

## View Logs

**Backend logs:**
```bash
tail -f /home/ec2-user/backend/backend.log
```

**Frontend logs:**
```bash
tail -f /home/ec2-user/frontend/frontend.log
```

## Access URLs

Once running, access:

**Frontend:**
```
http://YOUR_PUBLIC_IP:3000
```

**Backend API:**
```
http://YOUR_PUBLIC_IP:5000/api/health
http://YOUR_PUBLIC_IP:5000/api/far/v2/health
```

Get your public IP:
```bash
curl http://169.254.169.254/latest/meta-data/public-ipv4
```

Or check AWS Console → EC2 → Your Instance → Networking

## Troubleshooting

### Backend won't start?
1. Check if port 5000 is in use: `ss -tlnp | grep 5000`
2. Check logs: `tail -20 /home/ec2-user/backend/backend.log`
3. Verify virtual environment: `source /home/ec2-user/venv/bin/activate`

### Frontend won't start?
1. Check if port 3000 is in use: `ss -tlnp | grep 3000`
2. Check logs: `tail -20 /home/ec2-user/frontend/frontend.log`
3. Install dependencies: `cd /home/ec2-user/frontend && npm install`
4. Check .env file: `cat /home/ec2-user/frontend/.env`

### Can't access from external IP?
1. Check AWS Security Group allows ports 5000 and 3000
2. Verify services are listening on 0.0.0.0: `ss -tlnp | grep -E "3000|5000"`
3. Check firewall: `sudo firewall-cmd --list-all` or `sudo ufw status`

## Available Scripts

All scripts are in `/home/ec2-user/`:

- `start_all.sh` - Start both backend and frontend
- `start_backend.sh` - Start only backend
- `start_frontend.sh` - Start only frontend
- `stop_all.sh` - Stop both services
- `check_status.sh` - Check status of all services
- `expose_for_testing.sh` - Show exposure information

## Development Mode

For active development with auto-reload:

**Terminal 1 - Backend:**
```bash
cd /home/ec2-user/backend
source /home/ec2-user/venv/bin/activate
python3 app.py
# Press Ctrl+C to stop
```

**Terminal 2 - Frontend:**
```bash
cd /home/ec2-user/frontend
npm run dev -- --host 0.0.0.0 --port 3000
# Press Ctrl+C to stop
```

## Production Mode

For production, consider:
1. Using a process manager (PM2, systemd)
2. Running behind a reverse proxy (nginx)
3. Using HTTPS/SSL
4. Setting up proper logging and monitoring
