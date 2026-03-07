# How to Restart Frontend and Backend

## Quick Restart (Both Services)

### Option 1: Use the Restart Script (Recommended)
```bash
cd /home/ec2-user
./restart_all.sh
```

This will:
1. Stop both backend and frontend
2. Start both services fresh
3. Update frontend `.env` with correct API URL
4. Show you the access URLs and process IDs

## Individual Service Restart

### Restart Backend Only
```bash
# Stop backend
pkill -f "python.*app.py"

# Start backend
cd /home/ec2-user/backend
source /home/ec2-user/venv/bin/activate
nohup python3 -u app.py > backend.log 2>&1 &
```

Or use the script:
```bash
./stop_all.sh  # Stops both, then:
cd /home/ec2-user/backend
source /home/ec2-user/venv/bin/activate
nohup python3 -u app.py > backend.log 2>&1 &
```

### Restart Frontend Only
```bash
# Stop frontend
pkill -f "vite|node.*dev"

# Start frontend
cd /home/ec2-user/frontend
nohup npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
```

## Available Scripts

### 1. `restart_all.sh` - Restart Both Services
```bash
./restart_all.sh
```
- Stops both services
- Starts both services
- Updates frontend `.env` automatically

### 2. `start_all.sh` - Start Both Services
```bash
./start_all.sh
```
- Starts backend and frontend
- Updates frontend `.env` automatically
- Shows access URLs

### 3. `stop_all.sh` - Stop Both Services
```bash
./stop_all.sh
```
- Stops both backend and frontend
- Force kills if needed

### 4. `start_backend.sh` - Start Backend Only
```bash
./start_backend.sh
```

### 5. `start_frontend.sh` - Start Frontend Only
```bash
./start_frontend.sh
```

## Manual Restart Steps

### Complete Restart (Manual)

1. **Stop all services:**
   ```bash
   pkill -f "python.*app.py"
   pkill -f "vite|node.*dev"
   sleep 2
   ```

2. **Start backend:**
   ```bash
   cd /home/ec2-user/backend
   source /home/ec2-user/venv/bin/activate
   nohup python3 -u app.py > backend.log 2>&1 &
   ```

3. **Start frontend:**
   ```bash
   cd /home/ec2-user/frontend
   # Update .env if needed
   echo "VITE_API_URL=http://13.50.233.116:5000" > .env
   nohup npm run dev -- --host 0.0.0.0 --port 3000 > frontend.log 2>&1 &
   ```

## Check Status

### Check if services are running:
```bash
ps aux | grep -E "python.*app.py|vite|node.*dev" | grep -v grep
```

### Check ports:
```bash
sudo netstat -tlnp | grep -E ":5000|:3000"
```

### View logs:
```bash
# Backend logs
tail -f /home/ec2-user/backend/backend.log

# Frontend logs
tail -f /home/ec2-user/frontend/frontend.log
```

### Check service health:
```bash
# Backend health
curl http://localhost:5000/api/health

# Frontend (should show Vite dev server)
curl http://localhost:3000
```

## Troubleshooting

### Backend won't start
- Check if port 5000 is in use: `sudo lsof -i :5000`
- Check backend logs: `tail -50 /home/ec2-user/backend/backend.log`
- Verify virtual environment: `source /home/ec2-user/venv/bin/activate`

### Frontend won't start
- Check if port 3000 is in use: `sudo lsof -i :3000`
- Check frontend logs: `tail -50 /home/ec2-user/frontend/frontend.log`
- Verify `.env` file: `cat /home/ec2-user/frontend/.env`
- Clear node_modules and reinstall: `cd frontend && rm -rf node_modules && npm install`

### Services start but can't connect
- Check AWS Security Group allows ports 3000 and 5000
- Verify `.env` has correct public IP: `cat /home/ec2-user/frontend/.env`
- Check firewall: `sudo firewall-cmd --list-ports`

## Quick Reference

| Action | Command |
|--------|---------|
| Restart both | `./restart_all.sh` |
| Start both | `./start_all.sh` |
| Stop both | `./stop_all.sh` |
| Start backend | `./start_backend.sh` |
| Start frontend | `./start_frontend.sh` |
| Check status | `ps aux \| grep -E "python\|vite"` |
| View backend logs | `tail -f backend/backend.log` |
| View frontend logs | `tail -f frontend/frontend.log` |













