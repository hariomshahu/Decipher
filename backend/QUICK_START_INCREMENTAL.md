# Quick Start: Incremental Indexing

Get started with document tracking and incremental indexing in 5 minutes.

---

## Step 1: Test the Tracker

Check if tracker exists:

```bash
cd /home/ec2-user/new-rag
python3 test_tracker.py
```

**Expected Output (If Tracker Exists)**:
```
✓ Existing tracker found in S3
============================================================
INDEX TRACKER STATISTICS
============================================================
Total Processed:  5,247 files
  ✓ Successful:   5,240 files (99.9%)
  ✗ Failed:       7 files
============================================================
```

**Expected Output (First Time)**:
```
ℹ️  No existing tracker found in S3

This is normal if:
  • First time running the system
  • You haven't run the full indexer yet
```

---

## Step 2: Check What's New

See what documents need to be processed:

```bash
python3 incremental_indexer.py --stats-only
```

**Example Output**:
```
📊 Document Analysis:
  Total in S3:        5,312 documents
  Already processed:  5,247 documents
  New to process:     65 documents
```

---

## Step 3: Process New Documents

### If Tracker Exists (Incremental Update)

```bash
python3 incremental_indexer.py
```

This will:
- ✅ Only process NEW documents (65 in example above)
- ✅ Skip already-processed documents (5,247 in example)
- ✅ Update tracker automatically
- ✅ Take ~9 minutes instead of 70 minutes

### If No Tracker (First Time)

```bash
# Create tracker by running full indexer
python3 simple_index_creator.py
```

This will:
- Create 3 Pinecone indexes
- Process ALL documents
- Create tracker file in S3
- Take ~70 minutes for 5,000 documents

---

## Step 4: Verify Success

Check updated stats:

```bash
python3 incremental_indexer.py --stats-only
```

Should show:
```
📊 Document Analysis:
  Total in S3:        5,312 documents
  Already processed:  5,312 documents  ← Updated!
  New to process:     0 documents      ← All done!
```

---

## Daily Usage

### Add New Documents

```bash
# Upload to S3
aws s3 cp my_new_document.pdf s3://usaid-processed-files/docs/
```

### Process Incrementally

```bash
# Check what's new
python3 incremental_indexer.py --stats-only

# Process new documents
python3 incremental_indexer.py
```

**Time**: ~1 minute per 10 documents
**Cost**: ~$0.42 per document

---

## Common Commands

### Check Status
```bash
python3 incremental_indexer.py --stats-only
```

### Process New Documents
```bash
python3 incremental_indexer.py
```

### Retry Failed Documents
```bash
python3 incremental_indexer.py --retry-failed
```

### View Tracker Details
```bash
python3 index_tracker.py
```

### Test Tracker System
```bash
python3 test_tracker.py
```

---

## Configuration

Edit `.env` if needed:

```bash
nano .env
```

Key settings:
```bash
# S3 Configuration
S3_BUCKET=usaid-processed-files
S3_PREFIX=docs/

# Tracker Location
S3_TRACKER_KEY=index_tracker/processed_files.json

# Index Names (use -prod for production)
DENSE_INDEX_NAME=usaid-dense-prod
SPARSE_INDEX_NAME=usaid-sparse-prod
METADATA_INDEX_NAME=usaid-metadata-prod
```

---

## Troubleshooting

### "No existing tracker found"

**Solution**: Run full indexer first
```bash
python3 simple_index_creator.py
```

### "All documents already processed"

**Solution**: This is normal! No new documents to process.

### Some documents failed

**Solution**: Retry them
```bash
python3 incremental_indexer.py --retry-failed
```

---

## What Next?

### Daily/Weekly
- Run incremental indexer for new documents
- Check for failed documents and retry

### Monthly
- Backup tracker file
- Optional: Full reindex to verify consistency

### Documentation
- [INCREMENTAL_INDEXING_GUIDE.md](INCREMENTAL_INDEXING_GUIDE.md) - Complete guide
- [TRACKING_SYSTEM_SUMMARY.md](TRACKING_SYSTEM_SUMMARY.md) - Implementation details
- [BUILD_INDEX_GUIDE.md](BUILD_INDEX_GUIDE.md) - Initial setup guide

---

## Benefits Summary

| Aspect | Full Index | Incremental | Improvement |
|--------|-----------|-------------|-------------|
| Time (65 new) | 70 min | 9 min | **87% faster** |
| Cost (65 new) | $222 | $3 | **99% cheaper** |
| Survives crash | ❌ | ✅ | **Persistent** |
| Retry failed | Manual | ✅ Auto | **Easy** |

---

**Ready to start!** 🚀

Run: `python3 test_tracker.py`
