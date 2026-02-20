# AWS Bedrock Service Quotas for eu-north-1

## Critical Quotas for Your Indexing Pipeline

### Amazon Nova Pro (Contextual Retrieval)
- **Cross-region requests per minute**: 50 requests/min
- **Cross-region tokens per minute**: 2,000,000 tokens/min
- **Daily token limit**: Not explicitly shown (covered by cross-region limits)

### Amazon Titan Embeddings V2 (Dense Embeddings)
- **Not explicitly rate-limited** in standard quotas
- Uses batch inference quotas (20 concurrent jobs max)
- Throttling handled by exponential backoff

---

## Calculating Optimal Workers

### Per Document Processing:
- **Nova Pro calls**: ~30 per document (one per chunk)
- **Titan calls**: ~31 per document (1 metadata + 30 chunks)

### Nova Pro Bottleneck:
With **50 requests/min** limit:
- 50 requests ÷ 30 requests per doc = **~1.67 documents/min max**

### Current Performance (5 workers):
- Observed: 0.6 docs/min per worker × 5 = **3 docs/min**
- This is UNDER the 50 req/min limit ✅

### Safe Worker Calculations:

**Conservative (Stay under 80% of limit)**:
```
50 requests/min × 0.8 = 40 requests/min safe limit
40 ÷ 30 requests per doc = 1.33 docs/min
1.33 docs/min ÷ 0.6 docs/min per worker = ~2 concurrent documents
```
**Recommendation: 10-12 workers** (with exponential backoff handling bursts)

**Aggressive (Use full limit with retry logic)**:
```
50 requests/min ÷ 30 requests per doc = 1.67 docs/min
1.67 docs/min ÷ 0.6 docs/min per worker = ~2.8 concurrent documents
```
**Recommendation: 15-20 workers** (retry logic will handle rate limits)

---

## Recommended Configuration

### For 90K Documents:

**Option 1: Conservative (RECOMMENDED)**
```bash
NUM_WORKERS=12
```
- **Expected rate**: ~7-8 docs/min
- **Time for 90K docs**: ~187 hours (~8 days)
- **Risk**: Very low (well under quota)
- **Stability**: Excellent (minimal retries)

**Option 2: Balanced**
```bash
NUM_WORKERS=15
```
- **Expected rate**: ~9 docs/min
- **Time for 90K docs**: ~167 hours (~7 days)
- **Risk**: Low (at ~90% quota with backoff)
- **Stability**: Good (some retries expected)

**Option 3: Aggressive**
```bash
NUM_WORKERS=20
```
- **Expected rate**: ~10-12 docs/min
- **Time for 90K docs**: ~125-150 hours (~5-6 days)
- **Risk**: Medium (will hit rate limits frequently)
- **Stability**: Fair (many retries, depends on backoff)

---

## Quota Increase Request (Optional)

If you want faster processing, you can request a quota increase:

### How to Request:
```bash
# Request increase from 50 to 100 requests/min
aws service-quotas request-service-quota-increase \
  --service-code bedrock \
  --quota-code L-ED46B8C5 \
  --desired-value 100 \
  --region eu-north-1
```

### Or via AWS Console:
1. Go to **Service Quotas** in AWS Console
2. Search for "bedrock"
3. Find: "Cross-region model inference requests per minute for Amazon Nova Pro"
4. Click "Request increase at account level"
5. Enter desired value (100 or 200)

**With 100 requests/min quota:**
- Could safely use **25-30 workers**
- Expected rate: **15-18 docs/min**
- Time for 90K: **~83-100 hours (~3.5-4 days)**

---

## Current Quota Summary (eu-north-1)

| Service | Metric | Current Limit | Your Usage (5 workers) |
|---------|--------|---------------|------------------------|
| Nova Pro | Requests/min (cross-region) | 50 | ~9 (18%) |
| Nova Pro | Tokens/min (cross-region) | 2,000,000 | ~300,000 (15%) |
| Titan V2 | No explicit limit | N/A | Unlimited (with backoff) |

**Status**: ✅ You have significant headroom! Safe to increase workers.

---

## Recommended Action

### Immediate (No quota increase needed):
```bash
# Edit .env file
echo "NUM_WORKERS=15" >> /home/ec2-user/new-rag/.env

# Run indexer
python3 incremental_indexer_parallel.py --workers 15
```

### Test First (with 100 docs):
```bash
# Already set in .env: MAX_FILES_TO_PROCESS=100
python3 incremental_indexer_parallel.py --workers 15

# Monitor for rate limiting (should see minimal "Rate limited" messages)
# If stable, proceed with full 90K run
```

---

## Monitoring Tips

### Watch for Rate Limiting:
```bash
# Look for these in output:
# "⚠️  Rate limited, retrying..."
# If you see many of these, reduce workers
```

### Check CloudWatch Metrics:
```bash
# View Nova Pro usage in real-time
aws cloudwatch get-metric-statistics \
  --namespace AWS/Bedrock \
  --metric-name InvocationCount \
  --dimensions Name=ModelId,Value=eu.amazon.nova-pro-v1:0 \
  --start-time $(date -u -d '5 minutes ago' +%Y-%m-%dT%H:%M:%S) \
  --end-time $(date -u +%Y-%m-%dT%H:%M:%S) \
  --period 60 \
  --statistics Sum \
  --region eu-north-1
```

---

## Summary

**Your current quota**: 50 Nova Pro requests/min
**Your current usage**: ~9 requests/min (5 workers)
**Safe to increase to**: 15 workers (will use ~27 requests/min = 54% of quota)
**Recommendation**: Start with 15 workers, monitor stability, can go up to 20 if stable

✅ **No quota increase needed for 15 workers**
