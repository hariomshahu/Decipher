# Pre-Indexing Checks - Critical Issues Found

⚠️ **IMPORTANT**: Several issues found that need fixing before indexing 90,000 files!

---

## Critical Issues Found

### ❌ Issue 1: simple_index_creator.py Does NOT Use Tracker

**Problem**:
- The main indexer doesn't integrate with the tracker system
- If indexing crashes, you'll reprocess all documents from scratch
- No tracking of which documents succeeded/failed

**Impact for 90,000 files**:
- If crash at 50,000 docs → restart from 0 (lose ~40 hours of work!)
- No way to know which documents failed
- Can't resume from where it stopped

**Files affected**:
- `simple_index_creator.py` - missing tracker integration

**Fix Required**: Add tracker integration to simple_index_creator.py

---

### ❌ Issue 2: Namespace Mismatch in Dense Index

**Problem**:
Line 695 in `simple_index_creator.py`:
```python
dense_index.upsert(vectors=vectors, namespace="usaid")  # ❌ Using namespace
```

But in `hybrid_retriever.py` and `incremental_indexer.py`, no namespace is specified (uses default).

**Impact**:
- Dense index vectors go to "usaid" namespace
- Retrieval searches default namespace (empty!)
- **ZERO RESULTS** for all queries using dense index

**Fix Required**: Remove namespace or add to all retrieval code

---

### ❌ Issue 3: Nova Model ID Incorrect for eu-north-1

**Problem**:
Line 44 in both files:
```python
NOVA_MODEL_ID = os.getenv('NOVA_MODEL_ID', 'amazon.nova-pro-v1:0')
```

For AWS region `eu-north-1`, should be:
```python
NOVA_MODEL_ID = 'eu.amazon.nova-pro-v1:0'  # Note: eu. prefix
```

**Impact**:
- Contextual retrieval will fail
- All API calls to Nova Pro will error
- Fallback to basic chunking (loss of quality)

**Fix Required**: Use region-specific model ID

---

### ⚠️ Issue 4: No Error Recovery in Batch Upserts

**Problem**:
Lines 694-699 catch exceptions but don't track which documents failed:
```python
except Exception as e:
    print(f"  Error upserting: {e}")
    vectors = []  # ❌ Silently discards failed vectors
```

**Impact for 90,000 files**:
- Silent failures - you won't know what failed
- Lost vectors with no way to retry
- Incomplete index with missing documents

**Fix Required**: Log failed documents for retry

---

### ⚠️ Issue 5: Rate Limit Handling Missing

**Problem**:
No exponential backoff for AWS Bedrock rate limits.

**Impact for 90,000 files**:
- 90,000 docs × ~30 chunks = 2.7 million embedding calls
- Will hit rate limits (10,000+ requests/min)
- Script will crash with 429 errors

**Fix Required**: Add exponential backoff retry logic

---

### ⚠️ Issue 6: Memory Leaks in Large Batch Processing

**Problem**:
Vectors accumulate in memory, batch size is small (50), but documents are large.

**Impact for 90,000 files**:
- Each document creates ~30 vectors
- Large metadata stored in memory
- Potential OOM crashes after ~10,000 documents

**Fix Required**: Better memory management, periodic garbage collection

---

## Recommended Actions

### Option 1: Use Incremental Indexer (RECOMMENDED)

The `incremental_indexer.py` is better designed but also needs fixes. After fixes:

1. **Start with incremental indexer** (has tracker built-in)
2. **Process in batches** (e.g., 5,000 at a time)
3. **Monitor and resume** if crashes occur

**Benefits**:
- ✅ Tracker integration (survives crashes)
- ✅ Resume from where stopped
- ✅ Track failed documents
- ✅ Can process in batches

### Option 2: Fix simple_index_creator.py

Add tracker integration to the main indexer.

**Required changes**:
1. Import tracker
2. Check if document already processed before processing
3. Mark documents as processed/failed
4. Upload tracker periodically

---

## Immediate Fixes Needed

### Fix 1: Remove Namespace from Dense Index

**File**: `simple_index_creator.py` line 695

**Change**:
```python
# BEFORE:
dense_index.upsert(vectors=vectors, namespace="usaid")

# AFTER:
dense_index.upsert(vectors=vectors)  # Use default namespace
```

Also check line ~705 for final batch upsert.

### Fix 2: Fix Nova Model ID

**Files**:
- `simple_index_creator.py` line 44
- `incremental_indexer.py` (needs same fix)

**Change**:
```python
# BEFORE:
NOVA_MODEL_ID = os.getenv('NOVA_MODEL_ID', 'amazon.nova-pro-v1:0')

# AFTER:
# Determine region prefix for cross-region inference profile
region_prefix = AWS_REGION.split('-')[0]  # eu, us, ap, etc.
NOVA_MODEL_ID = os.getenv('NOVA_MODEL_ID', f'{region_prefix}.amazon.nova-pro-v1:0')
```

### Fix 3: Add Rate Limit Handling

**Function**: `get_titan_embedding()` in both files

**Add**:
```python
import time
from botocore.exceptions import ClientError

def get_titan_embedding(text: str, max_retries=5) -> List[float]:
    """Generate embedding with exponential backoff retry"""
    for attempt in range(max_retries):
        try:
            body = json.dumps({
                "inputText": text[:8000],
                "dimensions": EMBEDDING_DIMENSION,
                "normalize": True
            })

            response = bedrock_runtime.invoke_model(
                modelId='amazon.titan-embed-text-v2:0',
                contentType='application/json',
                accept='application/json',
                body=body
            )

            response_body = json.loads(response['body'].read())
            return response_body['embedding']

        except ClientError as e:
            if e.response['Error']['Code'] == 'ThrottlingException':
                if attempt < max_retries - 1:
                    wait_time = (2 ** attempt) + random.uniform(0, 1)
                    print(f"  ⚠️ Rate limited, waiting {wait_time:.1f}s...")
                    time.sleep(wait_time)
                    continue
            raise
        except Exception as e:
            print(f"  ⚠️ Error generating embedding: {e}")
            return None
```

---

## Testing Before Production

### Test 1: Small Batch Test

```bash
# Test with 100 documents first
nano .env
# Set: MAX_FILES_TO_PROCESS=100

python3 simple_index_creator.py
```

**Check**:
- ✅ No namespace errors
- ✅ Embeddings generate successfully
- ✅ Vectors appear in indexes
- ✅ Retrieval works

### Test 2: Medium Batch Test

```bash
# Test with 1,000 documents
nano .env
# Set: MAX_FILES_TO_PROCESS=1000

python3 simple_index_creator.py
```

**Check**:
- ✅ No rate limit errors
- ✅ No memory issues
- ✅ Processing completes
- ✅ All 1,000 docs indexed

### Test 3: Verify Retrieval

```bash
python3 test_5_methods.py
```

**Check**:
- ✅ All 5 methods return results
- ✅ No "zero results" errors
- ✅ Filters work correctly

---

## Safe Production Approach

For 90,000 documents, use this strategy:

### Phase 1: Test (100 docs)

```bash
MAX_FILES_TO_PROCESS=100
python3 simple_index_creator.py  # Test run
python3 test_5_methods.py        # Verify works
```

### Phase 2: Small Batch (1,000 docs)

```bash
MAX_FILES_TO_PROCESS=1000
python3 simple_index_creator.py  # ~14 minutes
```

### Phase 3: Medium Batch (5,000 docs)

```bash
MAX_FILES_TO_PROCESS=5000
python3 simple_index_creator.py  # ~70 minutes
```

### Phase 4: Full Production (90,000 docs)

**Option A**: Use incremental indexer (RECOMMENDED)
```bash
MAX_FILES_TO_PROCESS=0
python3 incremental_indexer.py  # Resumes if crashes
```

**Option B**: Run in batches
```bash
# Batch 1: 0-10,000
MAX_FILES_TO_PROCESS=10000
python3 simple_index_creator.py

# Batch 2: 10,000-20,000
# Use incremental indexer for remaining
python3 incremental_indexer.py
```

**Estimated Time**: 90,000 docs × 0.85s = ~21 hours
**Estimated Cost**: 90,000 docs × $0.042 = ~$3,780

---

## Critical Checks Before Starting

- [ ] Fix namespace issue (simple_index_creator.py line 695)
- [ ] Fix Nova model ID (use region prefix)
- [ ] Add rate limit retry logic
- [ ] Test with 100 documents first
- [ ] Verify retrieval works after test
- [ ] Set up monitoring (screen/tmux session)
- [ ] Have backup plan if crashes
- [ ] Ensure enough Pinecone storage quota
- [ ] Verify AWS Bedrock quota (90K docs needs ~2.7M API calls)

---

## Estimated Resources

### Time
- **Full run**: ~21 hours (90,000 docs)
- **With failures/retries**: ~24-26 hours
- **In batches**: 3-4 days (safer)

### Cost
- **Embeddings**: 90,000 × $0.042 = ~$3,780
- **Pinecone storage**: ~$1,260/month (2.7M vectors)
- **S3**: ~$5/month
- **Total one-time**: ~$3,785
- **Total monthly**: ~$1,265

### AWS Quotas Needed
- **Bedrock**: 10,000+ req/min (check quota)
- **Pinecone**: 2.7M vector capacity
- **S3**: Sufficient storage for 90K PDFs

---

## Summary

### DO NOT START YET - Fix These First:

1. ❌ **Namespace issue** - Will cause zero results
2. ❌ **Nova model ID** - Contextual retrieval will fail
3. ⚠️ **Rate limiting** - Will crash on large batches
4. ⚠️ **No tracker** - Can't resume if crashes

### What to Do:

1. **Apply fixes** (I can help with this)
2. **Test with 100 docs** first
3. **Verify retrieval works**
4. **Then scale to 1,000 → 5,000 → 90,000**

**DO NOT skip testing phase with 90,000 files!** 🚨

Would you like me to create the fixed versions now?
