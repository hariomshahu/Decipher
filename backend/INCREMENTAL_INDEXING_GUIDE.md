# Incremental Indexing Guide

This guide explains how to use the incremental indexing system that tracks processed documents in S3 and only indexes new files.

---

## Overview

**Problem**: Re-indexing all documents from scratch is time-consuming and expensive when you only have a few new documents.

**Solution**:
1. **Tracker File in S3** - Maintains a JSON file (`s3://bucket/index_tracker/processed_files.json`) with all processed documents
2. **Incremental Indexer** - Downloads tracker, finds new documents, and only processes those

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                         S3 Bucket                           │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  docs/                                                      │
│    ├── document1.pdf                                        │
│    ├── document2.pdf                                        │
│    └── ...                                                  │
│                                                             │
│  index_tracker/                                             │
│    └── processed_files.json  ← Tracks what's been indexed  │
│                                                             │
└─────────────────────────────────────────────────────────────┘
                            ↓
                    ┌───────────────┐
                    │ Tracker File  │
                    │   Structure   │
                    └───────────────┘
                            ↓
        {
          "version": "1.0",
          "last_updated": "2025-01-15T10:30:00Z",
          "total_processed": 5247,
          "processed_files": {
            "docs/doc1.pdf": {
              "timestamp": "2025-01-15T10:00:00Z",
              "chunks": 28,
              "status": "success"
            },
            "docs/doc2.pdf": {
              "timestamp": "2025-01-15T10:05:00Z",
              "chunks": 0,
              "status": "failed",
              "error": "Failed to download"
            }
          }
        }
```

---

## Quick Start

### First Time (Initial Index)

If you haven't indexed anything yet, run the full indexer first:

```bash
cd /home/ec2-user/new-rag

# Update .env for production
nano .env
# Set:
#   MAX_FILES_TO_PROCESS=0
#   DENSE_INDEX_NAME=usaid-dense-prod
#   S3_TRACKER_KEY=index_tracker/processed_files.json

# Run full indexer (this will create the tracker)
python3 simple_index_creator.py
```

### Incremental Updates (New Documents)

After initial index is complete, use incremental indexer for new documents:

```bash
# Check what's new
python3 incremental_indexer.py --stats-only

# Process only new documents
python3 incremental_indexer.py
```

---

## Commands

### 1. Check Tracker Status

See what's been processed and what's new:

```bash
python3 incremental_indexer.py --stats-only
```

**Output:**
```
============================================================
INDEX TRACKER STATISTICS
============================================================
Total Processed:  5,247 files
  ✓ Successful:   5,240 files (99.9%)
  ✗ Failed:       7 files

Last Updated:     2025-01-15T14:30:00Z

Index Names:
  • Metadata:     usaid-metadata-prod
  • Dense:        usaid-dense-prod
  • Sparse:       usaid-sparse-prod
============================================================

📊 Document Analysis:
  Total in S3:        5,312 documents
  Already processed:  5,247 documents
  New to process:     65 documents
```

### 2. View Tracker Details

```bash
python3 index_tracker.py
```

Shows:
- Total processed files
- Success/failure rates
- Sample processed files
- Failed files with error messages

### 3. Process New Documents Only

```bash
python3 incremental_indexer.py
```

This will:
1. Download tracker from S3
2. List all documents in S3
3. Find documents NOT in tracker
4. Process only those new documents
5. Update tracker in S3

**Output:**
```
📁 Listing all documents from s3://usaid-processed-files/docs/
✓ Found 5,312 total documents in S3

🔍 Finding new documents...

📊 Document Analysis:
  Total in S3:        5,312 documents
  Already processed:  5,247 documents
  New to process:     65 documents

Start incremental indexing? (yes/no): yes

🚀 Processing 65 documents...
================================================================================
Processing: 100%|████████████████████| 65/65 [08:32<00:00, 7.8 docs/min]

================================================================================
INCREMENTAL INDEXING COMPLETE
================================================================================
Documents Processed:  65
  ✓ Successful:       64
  ✗ Failed:           1
Time Elapsed:         8.5 minutes
Processing Rate:      7.5 docs/min
================================================================================
```

### 4. Retry Failed Documents

If some documents failed during processing, retry them:

```bash
python3 incremental_indexer.py --retry-failed
```

This will:
- Find all documents with `status: "failed"`
- Reset their status
- Attempt to reprocess them

---

## Tracker File Structure

### Location
```
s3://usaid-processed-files/index_tracker/processed_files.json
```

### Format

```json
{
  "version": "1.0",
  "last_updated": "2025-01-15T14:30:00.123456Z",
  "total_processed": 5247,
  "processed_files": {
    "docs/agriculture/kenya_farming.pdf": {
      "timestamp": "2025-01-15T10:00:00.123456Z",
      "chunks": 28,
      "status": "success"
    },
    "docs/education/tanzania_schools.pdf": {
      "timestamp": "2025-01-15T10:05:00.123456Z",
      "chunks": 35,
      "status": "success"
    },
    "docs/health/malawi_clinics.pdf": {
      "timestamp": "2025-01-15T10:08:00.123456Z",
      "chunks": 0,
      "status": "failed",
      "error": "Failed to generate embeddings"
    }
  },
  "index_names": {
    "metadata": "usaid-metadata-prod",
    "dense": "usaid-dense-prod",
    "sparse": "usaid-sparse-prod"
  }
}
```

### Fields

- **version**: Tracker format version
- **last_updated**: ISO timestamp of last update
- **total_processed**: Count of processed files
- **processed_files**: Dictionary of file keys → processing info
  - **timestamp**: When the file was processed
  - **chunks**: Number of chunks created (0 if failed)
  - **status**: "success" or "failed"
  - **error**: Error message (only if failed)
- **index_names**: Which Pinecone indexes were used

---

## How It Works

### Step 1: Download Tracker

```python
from index_tracker import IndexTracker

tracker = IndexTracker()
tracker.download_tracker()  # Downloads from S3

# Check if document is already processed
if tracker.is_processed('docs/my_document.pdf'):
    print("Already processed, skipping")
else:
    print("New document, processing...")
```

### Step 2: Find New Documents

```python
# List all documents in S3
all_docs = list_all_s3_documents()  # Returns 5,312 documents

# Get already processed
processed = tracker.get_processed_files()  # Returns 5,247 keys

# Find new ones
new_docs = [doc for doc in all_docs if doc['key'] not in processed]
# Returns 65 new documents
```

### Step 3: Process New Documents

```python
for doc in new_docs:
    try:
        # Download, chunk, embed, upload to Pinecone
        process_document(doc, tracker, indexes)

        # Mark as successful
        tracker.mark_processed(doc['key'], num_chunks=28)

    except Exception as e:
        # Mark as failed
        tracker.mark_failed(doc['key'], str(e))
```

### Step 4: Upload Tracker

```python
# Upload updated tracker to S3
tracker.upload_tracker()
```

The tracker is uploaded:
- After processing every 50 documents (periodic saves)
- At the end of processing (final save)

---

## Workflows

### Workflow 1: Daily Updates

You upload new documents to S3 daily. Run incremental indexer to keep index current:

```bash
# Daily cron job
0 2 * * * cd /home/ec2-user/new-rag && python3 incremental_indexer.py
```

### Workflow 2: Manual Updates

You manually add documents and want to update index:

```bash
# Check what's new
python3 incremental_indexer.py --stats-only

# If satisfied, process new documents
python3 incremental_indexer.py
```

### Workflow 3: Rebuild from Scratch

Delete tracker and re-index everything:

```bash
# Delete tracker from S3
aws s3 rm s3://usaid-processed-files/index_tracker/processed_files.json

# Delete existing indexes
python3 recreate_indexes.py

# Run full indexer (creates new tracker)
python3 simple_index_creator.py
```

### Workflow 4: Fix Failed Documents

Some documents failed. Fix the issue and retry:

```bash
# See what failed
python3 index_tracker.py

# Retry failed documents
python3 incremental_indexer.py --retry-failed
```

---

## Configuration

### Environment Variables

Add to `.env`:

```bash
# S3 Tracker Configuration
S3_TRACKER_KEY=index_tracker/processed_files.json

# Optional: Change tracker location
# S3_TRACKER_KEY=tracking/my_custom_tracker.json
```

### Customize Tracker Location

Different environments (dev/prod) can use different trackers:

```bash
# Development
S3_TRACKER_KEY=index_tracker/processed_files_dev.json
DENSE_INDEX_NAME=usaid-dense-dev

# Production
S3_TRACKER_KEY=index_tracker/processed_files_prod.json
DENSE_INDEX_NAME=usaid-dense-prod
```

---

## Troubleshooting

### Issue: "No existing tracker found"

**Cause**: First time running, or tracker was deleted

**Solution**:
- Run full indexer first: `python3 simple_index_creator.py`
- This creates the initial tracker
- Then use incremental indexer for updates

### Issue: "All documents already processed"

**Cause**: No new documents in S3

**Solution**:
- This is normal if no new documents added
- Upload new documents to S3 first
- Run incremental indexer again

### Issue: "Tracker shows wrong index names"

**Cause**: You renamed indexes but tracker has old names

**Solution**:
```bash
# Option 1: Delete tracker and rebuild
aws s3 rm s3://usaid-processed-files/index_tracker/processed_files.json
python3 simple_index_creator.py

# Option 2: Manually update tracker
# Download, edit JSON, re-upload
aws s3 cp s3://usaid-processed-files/index_tracker/processed_files.json ./
# Edit index_names in JSON
aws s3 cp ./processed_files.json s3://usaid-processed-files/index_tracker/
```

### Issue: Failed documents not retrying

**Cause**: Failed status blocks reprocessing

**Solution**:
```bash
# Use --retry-failed flag
python3 incremental_indexer.py --retry-failed
```

### Issue: Tracker out of sync with indexes

**Cause**: Tracker says processed but not in Pinecone

**Solution**:
```bash
# Verify index stats
python3 << EOF
from pinecone import Pinecone
import os
from dotenv import load_dotenv

load_dotenv()
pc = Pinecone(api_key=os.getenv('PINECONE_API_KEY'))

index = pc.Index('usaid-metadata-prod')
stats = index.describe_index_stats()
print(f"Vectors in index: {stats['total_vector_count']:,}")
EOF

# Compare with tracker
python3 incremental_indexer.py --stats-only

# If mismatch, rebuild from scratch
```

---

## API Reference

### IndexTracker Class

```python
from index_tracker import IndexTracker

tracker = IndexTracker()
```

**Methods:**

- `download_tracker() -> bool`
  - Download tracker from S3
  - Returns True if exists, False if not found

- `upload_tracker()`
  - Upload tracker to S3
  - Updates timestamp and counts automatically

- `is_processed(s3_key: str) -> bool`
  - Check if document is processed

- `mark_processed(s3_key: str, num_chunks: int, status='success')`
  - Mark document as successfully processed

- `mark_failed(s3_key: str, error: str)`
  - Mark document as failed with error message

- `get_processed_files() -> Set[str]`
  - Get set of all processed file keys

- `get_successful_files() -> Set[str]`
  - Get set of successfully processed file keys

- `get_failed_files() -> List[Dict]`
  - Get list of failed files with error details

- `get_stats() -> Dict`
  - Get statistics (total, successful, failed, etc.)

- `print_stats()`
  - Print formatted statistics

- `retry_failed_files() -> List[str]`
  - Get list of failed file keys for retry

- `reset_failed_files()`
  - Remove failed files from tracker (to retry)

---

## Performance

### Time Comparison

**Full Re-index (5,247 documents)**:
- Time: ~70 minutes
- Cost: ~$222 (embeddings + storage)

**Incremental Update (65 new documents)**:
- Time: ~9 minutes
- Cost: ~$3 (embeddings only)

**Savings**: 87% time, 99% cost for small updates!

### Tracker Size

- ~1 KB per 10 documents
- 5,000 documents = ~500 KB
- 10,000 documents = ~1 MB
- S3 storage: negligible cost

### Network Traffic

- Tracker download: <1 MB
- Tracker upload: <1 MB
- Total overhead: <2 MB (negligible)

---

## Best Practices

### 1. Regular Backups

Backup tracker periodically:

```bash
# Backup tracker
aws s3 cp \
  s3://usaid-processed-files/index_tracker/processed_files.json \
  s3://usaid-processed-files/index_tracker/backups/processed_files_$(date +%Y%m%d).json
```

### 2. Monitor Failed Documents

Set up alerts for failed documents:

```bash
# Check failure rate
python3 << EOF
from index_tracker import IndexTracker

tracker = IndexTracker()
tracker.download_tracker()
stats = tracker.get_stats()

failure_rate = (stats['failed'] / stats['total_processed']) * 100

if failure_rate > 5:
    print(f"⚠️ High failure rate: {failure_rate:.1f}%")
    # Send alert (email, Slack, etc.)
EOF
```

### 3. Periodic Full Reindex

Even with incremental indexing, do full reindex occasionally:

- **Monthly**: Verify consistency
- **After major changes**: New embedding model, new metadata schema, etc.
- **On index corruption**: If Pinecone data is lost/corrupted

### 4. Use Version Control

Track changes to tracking format:

```json
{
  "version": "1.0",  // Increment when format changes
  ...
}
```

---

## Comparison with Full Indexing

| Aspect | Full Index | Incremental Index |
|--------|-----------|-------------------|
| **First Run** | Required | Not possible |
| **Subsequent Runs** | Re-processes all | Only new docs |
| **Time (5k docs)** | ~70 minutes | ~9 minutes (65 new) |
| **Cost (5k docs)** | ~$222 | ~$3 (65 new) |
| **Complexity** | Simple | Requires tracker |
| **Reliability** | High | High (with backups) |
| **Use Case** | Initial setup, major changes | Daily updates, small additions |

---

## Summary

### Initial Setup

1. Run full indexer first:
   ```bash
   python3 simple_index_creator.py
   ```

2. This creates tracker in S3:
   ```
   s3://usaid-processed-files/index_tracker/processed_files.json
   ```

### Daily Usage

1. Add new documents to S3 `docs/` folder

2. Run incremental indexer:
   ```bash
   python3 incremental_indexer.py
   ```

3. Only new documents are processed

4. Tracker is updated automatically

### Benefits

- ✅ **87% faster** - Only process new documents
- ✅ **99% cheaper** - No redundant embedding costs
- ✅ **Persistent tracking** - Survives restarts, stored in S3
- ✅ **Retry failed** - Easy to fix and retry failed documents
- ✅ **Transparent** - See exactly what's processed and what's new

---

**Ready to use!** 🚀

Start with: `python3 incremental_indexer.py --stats-only`
