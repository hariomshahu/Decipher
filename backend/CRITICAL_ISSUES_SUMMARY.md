# Critical Issues Summary - MUST FIX BEFORE INDEXING 90K FILES

## 🚨 STOP - DO NOT START INDEXING YET

Found **6 critical issues** that will cause failures with 90,000 files.

---

## Issue #1: Namespace Mismatch (CRITICAL - ZERO RESULTS)

**File**: `simple_index_creator.py` line 695, 704

**Problem**:
```python
dense_index.upsert(vectors=vectors, namespace="usaid")  # ❌ Wrong!
```

But `hybrid_retriever.py` searches default namespace (no namespace specified).

**Impact**: All dense searches return ZERO results!

**Fix**: Remove `namespace="usaid"` from both upsert calls

---

## Issue #2: Nova Model ID Wrong for EU Region (CRITICAL)

**Files**:
- `simple_index_creator.py` line 44
- `incremental_indexer.py` (same issue)
- `.env` line 28

**Problem**:
```python
NOVA_MODEL_ID=amazon.nova-pro-v1:0  # ❌ Missing region prefix
```

For `AWS_REGION=eu-north-1`, needs:
```python
NOVA_MODEL_ID=eu.amazon.nova-pro-v1:0  # ✓ Correct
```

**Impact**: All contextual retrieval API calls will fail with "Invalid model ID"

**Fix**: Use `eu.amazon.nova-pro-v1:0` or auto-detect from region

---

## Issue #3: No Tracker in simple_index_creator.py (HIGH)

**Problem**: Main indexer doesn't use tracker system

**Impact**:
- ❌ If crashes at 50,000 docs → restart from 0 (lose ~40 hours!)
- ❌ No way to resume
- ❌ No tracking of failures

**Fix**: Add tracker integration OR use `incremental_indexer.py` instead

---

## Issue #4: No Rate Limit Handling (HIGH)

**Problem**: No exponential backoff for AWS Bedrock

**Impact**:
- 90,000 docs × 30 chunks = 2.7M API calls
- Will hit rate limits and crash
- Script fails with 429 errors

**Fix**: Add retry logic with exponential backoff

---

## Issue #5: Silent Failure Handling (MEDIUM)

**Problem**: Exceptions caught but failures not logged

```python
except Exception as e:
    print(f"  Error: {e}")
    vectors = []  # ❌ Silently discards, no tracking
```

**Impact**: Lost documents with no way to know which failed

**Fix**: Log failed documents for retry

---

## Issue #6: Index Names Still Using "demo" (MEDIUM)

**File**: `.env` lines 13-15

**Problem**:
```bash
DENSE_INDEX_NAME=usaid-dense-demo      # ❌ Still demo
SPARSE_INDEX_NAME=usaid-sparse-demo
METADATA_INDEX_NAME=usaid-metadata-demo
```

**Impact**: Might conflict with existing test indexes

**Fix**: Change to production names before indexing 90K

---

## What You Need To Fix

### Critical (Must Fix):
1. ✅ Remove namespace from dense_index.upsert() calls
2. ✅ Fix Nova model ID to use `eu.` prefix
3. ✅ Change index names to `-prod` suffix

### High Priority (Recommended):
4. ✅ Use incremental_indexer.py instead (has tracker)
5. ✅ Add rate limit retry logic
6. ✅ Test with 100 docs first

---

## Quick Fix Commands

I can create fixed versions of these files for you. Would you like me to:

1. **Fix simple_index_creator.py** with all corrections
2. **Fix incremental_indexer.py** with Nova model ID
3. **Create production .env** with correct settings
4. **Add rate limit handling** to both files

---

## Recommended Approach

### Option A: Use Incremental Indexer (SAFEST)

```bash
# 1. Fix incremental_indexer.py (I'll do this)
# 2. Update .env to production names
# 3. Test with 100 docs
# 4. Run full indexing with tracker

python3 incremental_indexer.py  # Has tracker, can resume
```

**Benefits**:
- ✅ Tracker built-in (survives crashes)
- ✅ Can resume if interrupted
- ✅ Tracks all failures
- ✅ Safer for 90K files

### Option B: Fix simple_index_creator.py

```bash
# 1. Fix all 6 issues in simple_index_creator.py
# 2. Add tracker integration
# 3. Test thoroughly
# 4. Run full indexing

python3 simple_index_creator.py  # Traditional approach
```

**Drawbacks**:
- ❌ More risky (no resume capability without tracker)
- ❌ If crash → start over

---

## My Recommendation

**Use incremental_indexer.py with these fixes:**

1. Fix Nova model ID
2. Update .env to production index names
3. Add rate limit handling
4. Test with 100 docs
5. Then run for all 90,000

**Estimated Time**: ~21 hours
**Estimated Cost**: ~$3,780 (one-time)

---

## Next Steps

1. I'll create fixed versions of the files
2. You test with 100 documents
3. Verify retrieval works
4. Then run for full 90,000

**Should I create the fixed versions now?** (yes/no)
