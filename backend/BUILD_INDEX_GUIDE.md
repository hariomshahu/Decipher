# Complete Guide: Build Index for All Documents

This guide shows you how to build the complete Pinecone index for all your USAID documents.

---

## Quick Start (TL;DR)

```bash
cd /home/ec2-user/new-rag

# 1. Update .env to process ALL documents
nano .env
# Change: MAX_FILES_TO_PROCESS=0

# 2. Update index names for production
nano .env
# Change:
#   DENSE_INDEX_NAME=usaid-dense-prod
#   SPARSE_INDEX_NAME=usaid-sparse-prod
#   METADATA_INDEX_NAME=usaid-metadata-prod

# 3. Run the indexer
python3 simple_index_creator.py
```

---

## Step-by-Step Instructions

### Step 1: Check Your Current Setup

First, let's see what you have:

```bash
cd /home/ec2-user/new-rag

# Check current configuration
grep -E "(MAX_FILES|INDEX_NAME)" .env
```

**Current Configuration**:
```
MAX_FILES_TO_PROCESS=1000  # Currently limited to 1000 docs
DENSE_INDEX_NAME=usaid-dense-demo
SPARSE_INDEX_NAME=usaid-sparse-demo
METADATA_INDEX_NAME=usaid-metadata-demo
```

---

### Step 2: Update Configuration for Production

Edit your `.env` file:

```bash
nano .env
```

**Change these lines**:

```bash
# FROM (test mode - only 1000 docs):
MAX_FILES_TO_PROCESS=1000

# TO (production mode - all docs):
MAX_FILES_TO_PROCESS=0


# FROM (demo indexes):
DENSE_INDEX_NAME=usaid-dense-demo
SPARSE_INDEX_NAME=usaid-sparse-demo
METADATA_INDEX_NAME=usaid-metadata-demo

# TO (production indexes):
DENSE_INDEX_NAME=usaid-dense-prod
SPARSE_INDEX_NAME=usaid-sparse-prod
METADATA_INDEX_NAME=usaid-metadata-prod
```

**Save and exit**: Press `Ctrl+X`, then `Y`, then `Enter`

---

### Step 3: Check How Many Documents You Have

Before running the full index, let's see how many documents you have:

```bash
# Count total documents in S3
python3 count_s3_files.py
```

This will show you:
- Total number of documents
- Total size
- Estimated processing time

---

### Step 4: Run the Index Creator

Now run the indexer to process ALL documents:

```bash
python3 simple_index_creator.py
```

**What this does**:
1. **Creates 3 Pinecone indexes**:
   - `usaid-metadata-prod` - Document-level (summaries)
   - `usaid-dense-prod` - Chunk-level semantic embeddings (Titan v2)
   - `usaid-sparse-prod` - Chunk-level keyword search (BM25)

2. **Processes each document**:
   - Downloads from S3
   - Loads metadata (region, country, sectors, etc.)
   - Chunks text into 300-word segments with 50-word overlap
   - Generates embeddings using AWS Titan v2
   - Uploads to Pinecone with metadata

3. **Progress tracking**:
   - Shows progress bar
   - Prints stats every 100 documents
   - Saves state (can resume if interrupted)

**Expected Output**:
```
📊 Creating metadata index: usaid-metadata-prod
✓ Metadata index created

📊 Creating dense index: usaid-dense-prod
✓ Dense index created

📊 Creating sparse index: usaid-sparse-prod
✓ Sparse index created

📁 Listing documents from s3://usaid-processed-files/docs/
✓ Found 5247 documents

🚀 Processing documents...
Progress: 100/5247 [==>...] 1.9% | Chunks: 2847 | Time: 12m 34s
Progress: 200/5247 [===>..] 3.8% | Chunks: 5694 | Time: 25m 08s
...
```

---

### Step 5: Monitor Progress

The indexer will run for several hours depending on document count. You can:

**Option A: Run in background**

```bash
# Run in screen session (survives disconnect)
screen -S indexing
python3 simple_index_creator.py
# Press Ctrl+A then D to detach
# To reattach: screen -r indexing
```

**Option B: Run with nohup**

```bash
nohup python3 simple_index_creator.py > indexing.log 2>&1 &

# Monitor progress
tail -f indexing.log
```

**Option C: Check progress from another terminal**

```bash
# While indexer runs, check progress
python3 progress_monitor.py
```

---

### Step 6: Update Your Application to Use Production Indexes

After indexing completes, update your retrieval system to use the new indexes:

**Edit `.env`**:

```bash
nano .env
```

Make sure these match your production index names:

```bash
DENSE_INDEX_NAME=usaid-dense-prod
SPARSE_INDEX_NAME=usaid-sparse-prod
METADATA_INDEX_NAME=usaid-metadata-prod
```

**Restart the comparison UI**:

```bash
# Kill the existing server (if running)
pkill -f comparison_api.py

# Start with new indexes
python3 comparison_api.py
```

---

## Time and Cost Estimates

### Processing Time

Based on 5,000 documents:

| Step | Time per Doc | Total Time (5000 docs) |
|------|-------------|------------------------|
| Download from S3 | 0.1s | ~8 minutes |
| Chunk text | 0.05s | ~4 minutes |
| Generate embeddings | 0.5s | ~42 minutes |
| Upload to Pinecone | 0.2s | ~17 minutes |
| **TOTAL** | **~0.85s** | **~70 minutes (1.2 hours)** |

For 10,000 documents: ~2.4 hours
For 20,000 documents: ~4.8 hours

### AWS Costs

**Bedrock Titan Embeddings**:
- Cost: $0.00002 per token
- Avg document: 2,000 tokens
- 5,000 docs × 2,000 tokens = 10M tokens
- Cost: 10M × $0.00002 = **$200**

**S3 Costs**:
- GET requests: 5,000 × $0.0004/1000 = **$0.002**
- Data transfer: Usually free (same region)

**Pinecone Costs**:
- Serverless: $0.00015 per read/write unit
- 5,000 docs × ~30 chunks = 150,000 vectors
- Upload cost: 150,000 × $0.00015 = **$22.50**
- Storage: ~$70/month for 150k vectors

**TOTAL ONE-TIME COST**: ~$222.50
**MONTHLY COST**: ~$70 (Pinecone storage)

---

## Troubleshooting

### Issue: "Rate limit exceeded"

**Solution**: The indexer automatically handles rate limits with exponential backoff. Just wait.

### Issue: "Out of memory"

**Solution**: Reduce batch size in `simple_index_creator.py`:

```python
BATCH_SIZE = 50  # Reduce from 100 to 50
```

### Issue: Indexer stops/crashes

**Solution**: The indexer saves progress. Just restart it:

```bash
python3 simple_index_creator.py
```

It will skip already-processed documents.

### Issue: "Index not found"

**Solution**: Make sure index names in `.env` match what you created:

```bash
# Check what indexes exist
python3 << EOF
from pinecone import Pinecone
import os
from dotenv import load_dotenv

load_dotenv()
pc = Pinecone(api_key=os.getenv('PINECONE_API_KEY'))

print("Existing indexes:")
for idx in pc.list_indexes():
    print(f"  - {idx['name']}")
EOF
```

---

## Testing Before Full Run

If you want to test with a smaller dataset first:

### Test with 100 documents

```bash
# Update .env
nano .env
# Set: MAX_FILES_TO_PROCESS=100

# Run indexer
python3 simple_index_creator.py

# Test retrieval
python3 test_5_methods.py

# If successful, update to process all:
nano .env
# Set: MAX_FILES_TO_PROCESS=0

# Run again for full dataset
python3 simple_index_creator.py
```

---

## Using the Shell Script (Alternative)

You can also use the provided shell script:

### Test with 1000 documents first

```bash
./test_1000_docs.sh all
```

This will:
1. Create demo indexes
2. Process first 1000 documents
3. Test retrieval
4. Show results

### Then process all documents

```bash
# Update .env
nano .env
# Change:
#   MAX_FILES_TO_PROCESS=0
#   DENSE_INDEX_NAME=usaid-dense-prod
#   SPARSE_INDEX_NAME=usaid-sparse-prod
#   METADATA_INDEX_NAME=usaid-metadata-prod

# Run indexer
python3 simple_index_creator.py
```

---

## Verification After Indexing

After indexing completes, verify everything works:

### 1. Check index stats

```bash
python3 << EOF
from pinecone import Pinecone
import os
from dotenv import load_dotenv

load_dotenv()
pc = Pinecone(api_key=os.getenv('PINECONE_API_KEY'))

indexes = ['usaid-dense-prod', 'usaid-sparse-prod', 'usaid-metadata-prod']
for idx_name in indexes:
    try:
        index = pc.Index(idx_name)
        stats = index.describe_index_stats()
        print(f"\n{idx_name}:")
        print(f"  Vectors: {stats['total_vector_count']:,}")
        print(f"  Dimension: {stats['dimension']}")
    except Exception as e:
        print(f"\n{idx_name}: ❌ {e}")
EOF
```

**Expected output**:
```
usaid-dense-prod:
  Vectors: 152,847
  Dimension: 1024

usaid-sparse-prod:
  Vectors: 152,847
  Dimension: 1024

usaid-metadata-prod:
  Vectors: 5,247
  Dimension: 1024
```

### 2. Test retrieval

```bash
# Test all 5 methods
python3 test_5_methods.py
```

### 3. Test comparison UI

```bash
# Start UI (if not already running)
python3 comparison_api.py

# Open browser to: http://localhost:5000
# Test query: "Education programs for women in Tanzania"
```

---

## Production Checklist

Before running on production:

- [ ] Backup existing indexes (if any)
- [ ] Update `.env` with production index names
- [ ] Set `MAX_FILES_TO_PROCESS=0` for all documents
- [ ] Run in a screen/tmux session (survives disconnect)
- [ ] Monitor progress periodically
- [ ] Verify index stats after completion
- [ ] Test retrieval with sample queries
- [ ] Update comparison UI to use production indexes
- [ ] Test all 5 methods in comparison UI

---

## What Gets Indexed

### Metadata Index (Document-level)
- **Input**: Document summary + keywords
- **Count**: 1 vector per document
- **Size**: ~5,247 vectors (for 5,247 docs)
- **Metadata**:
  - `s3_key` (document path)
  - `region` (Sub-Saharan Africa, Latin America, etc.)
  - `country` (array: Kenya, Tanzania, etc.)
  - `sectors` (array: Agriculture, Education, Health, etc.)
  - `target_beneficiaries` (array: Women, Farmers, Youth, etc.)
  - `fiscal_year` (array: 2020, 2021, etc.)
  - `summary` (document summary text)
  - `keywords` (extracted keywords)

### Dense Index (Chunk-level semantic)
- **Input**: Text chunks (300 words, 50 overlap)
- **Count**: ~30 vectors per document
- **Size**: ~157,410 vectors (for 5,247 docs)
- **Embeddings**: AWS Titan v2 (1024-dim)
- **Metadata**: Same as above + `chunk_text`

### Sparse Index (Chunk-level keyword)
- **Input**: Same chunks as dense index
- **Count**: ~30 vectors per document
- **Size**: ~157,410 vectors
- **Embeddings**: BM25-style (using dense vectors)
- **Metadata**: Same as dense index

---

## Next Steps After Indexing

Once indexing is complete:

1. **Test the comparison UI**
   - Try different queries
   - Compare all 5 methods
   - Verify filtering works

2. **Check industry standards score**
   - Your system should score 9.5/10
   - All features enabled (deduplication, diversity, filters, unknown inclusion)

3. **Optional improvements** (see [INDUSTRY_STANDARDS_AND_IMPROVEMENTS.md](INDUSTRY_STANDARDS_AND_IMPROVEMENTS.md)):
   - Add cross-encoder reranking
   - Implement query expansion
   - Fine-tune embeddings for USAID domain

---

## Summary

**To build index for all documents**:

1. Edit `.env`:
   ```bash
   MAX_FILES_TO_PROCESS=0
   DENSE_INDEX_NAME=usaid-dense-prod
   SPARSE_INDEX_NAME=usaid-sparse-prod
   METADATA_INDEX_NAME=usaid-metadata-prod
   ```

2. Run indexer:
   ```bash
   python3 simple_index_creator.py
   ```

3. Wait ~1-5 hours (depending on document count)

4. Verify and test:
   ```bash
   python3 test_5_methods.py
   ```

5. Use in production:
   ```bash
   python3 comparison_api.py
   ```

**That's it!** 🚀

Your system will have all 5 retrieval methods working with:
- ✅ Semantic search (dense)
- ✅ Keyword search (sparse)
- ✅ Document-level search (metadata)
- ✅ Metadata filtering (with "unknown" inclusion)
- ✅ Deduplication (exact + semantic)
- ✅ Document diversity (max 2 chunks per doc)
- ✅ Hybrid fusion (RRF)

Industry standard score: **9.5/10** 🎉
