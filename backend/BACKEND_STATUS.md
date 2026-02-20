# Backend Server Status

## ✅ Backend Server is Running

**Status**: Active and responding

### Server Details:
- **URL**: http://localhost:5000
- **Status**: Running in debug mode
- **Process ID**: Check with `ps aux | grep comparison_api`

### Available Endpoints:

#### Health Checks:
- `GET /api/health` - Main API health check
- `GET /api/chat/health` - Chat API health check

#### Chat Endpoints:
- `POST /api/chat/stream` - Streaming chat with SSE
- `POST /api/chat/upload` - File upload for chat context

#### Comparison Endpoints:
- `POST /api/compare` - Compare retrieval methods
- `POST /api/extract-filters` - Extract filters from query
- `GET /api/taxonomy` - Get taxonomy data

### To Check Server Status:

```bash
# Check if server is running
ps aux | grep comparison_api

# Test health endpoint
curl http://localhost:5000/api/health

# View server logs
tail -f /tmp/backend.log
```

### To Restart Server:

```bash
# Stop existing server
pkill -f comparison_api.py

# Start server in background
cd /home/ec2-user/new-rag
nohup python3 comparison_api.py > /tmp/backend.log 2>&1 &
```

### Frontend Configuration:

The frontend is configured to connect to:
- `VITE_API_URL=http://localhost:5000` (in `.env` file)

Make sure both frontend and backend are running:
- **Backend**: Port 5000 ✅
- **Frontend**: Port 5173 ✅







