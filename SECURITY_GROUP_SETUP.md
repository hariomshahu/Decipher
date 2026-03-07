# AWS Security Group Configuration

## Quick Answer

**You typically DON'T need to add outbound rules** - AWS Security Groups allow all outbound traffic by default.

However, if your Security Group has been customized to restrict outbound traffic, you'll need to add rules.

## Inbound Rules (REQUIRED)

These allow external clients to connect to your server:

| Type | Port | Source | Description |
|------|------|--------|-------------|
| Custom TCP | 3000 | 0.0.0.0/0 | Frontend (React/Vite) |
| Custom TCP | 5000 | 0.0.0.0/0 | Backend API (Flask) |

**Steps:**
1. AWS Console → EC2 → Instances
2. Select your instance → Security tab
3. Click Security Group → Edit Inbound Rules
4. Add the two rules above
5. Save

## Outbound Rules (Usually NOT Needed)

### Default Behavior
- **AWS Security Groups allow ALL outbound traffic by default**
- You only need to configure outbound if it was restricted

### What Backend Needs Outbound Access For

If your Security Group restricts outbound, add these rules:

| Type | Port | Destination | Description |
|------|------|------------|-------------|
| HTTPS | 443 | 0.0.0.0/0 | AWS Bedrock API, AWS S3, Pinecone API |
| HTTPS | 443 | acquisition.gov | FAR website scraping |
| Custom TCP | 443 | *.amazonaws.com | AWS services (Bedrock, S3) |
| Custom TCP | 443 | *.pinecone.io | Pinecone vector database |

### Check Your Current Outbound Rules

**AWS Console:**
1. EC2 → Security Groups
2. Select your Security Group
3. Check "Outbound rules" tab

**If it shows "All traffic" → 0.0.0.0/0, you're good!**

**If it's restricted or empty, add:**
- Type: All traffic
- Destination: 0.0.0.0/0
- Description: Allow all outbound (for AWS services)

## Testing Outbound Connectivity

From your VM, test if outbound is working:

```bash
# Test AWS Bedrock (if configured)
curl -I https://bedrock-runtime.us-east-1.amazonaws.com

# Test S3
curl -I https://s3.amazonaws.com

# Test Pinecone
curl -I https://api.pinecone.io

# Test acquisition.gov
curl -I https://www.acquisition.gov
```

If these fail, you may need outbound rules.

## Recommended Security Group Setup

### For Testing/Development:
**Inbound:**
- Port 3000 from 0.0.0.0/0 (or your IP)
- Port 5000 from 0.0.0.0/0 (or your IP)

**Outbound:**
- All traffic to 0.0.0.0/0 (default - usually already set)

### For Production:
**Inbound:**
- Port 3000 from your office IP or VPN
- Port 5000 from your office IP or VPN
- Or use a load balancer/API gateway

**Outbound:**
- HTTPS (443) to 0.0.0.0/0 (for AWS services)
- Or restrict to specific AWS service endpoints

## Troubleshooting

### Frontend can't connect to backend?
1. ✅ Check Inbound rule for port 5000
2. ✅ Verify backend is running: `curl http://localhost:5000/api/health`
3. ✅ Check backend is listening on 0.0.0.0: `ss -tlnp | grep 5000`

### Backend can't call AWS services?
1. ✅ Check Outbound rules allow HTTPS (443)
2. ✅ Verify IAM role has permissions for Bedrock/S3
3. ✅ Test connectivity: `curl -I https://bedrock-runtime.us-east-1.amazonaws.com`

### Backend can't access Pinecone?
1. ✅ Check Outbound rules allow HTTPS (443)
2. ✅ Verify Pinecone API key is set
3. ✅ Test: `curl -I https://api.pinecone.io`

## Summary

**For your current setup:**
- ✅ **Inbound rules are REQUIRED** - Add ports 3000 and 5000
- ❌ **Outbound rules are usually NOT needed** - Default allows all outbound
- ⚠️ **Only add outbound rules if your Security Group was customized to restrict them**

## Quick Check Script

```bash
# Check if outbound is working
echo "Testing outbound connectivity..."
curl -I --connect-timeout 5 https://www.google.com 2>&1 | head -1
```

If this fails, you may need to add outbound rules.
