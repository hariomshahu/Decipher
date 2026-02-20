# Incremental Indexing System

Track processed documents in S3 and only index new files.

---

## Quick Reference

### Check Status
```bash
python3 incremental_indexer.py --stats-only
```

Shows:
- Total documents in S3
- Already processed documents
- New documents to process
- Failed documents (if any)

### Process New Documents
```bash
python3 incremental_indexer.py
```

Only processes documents NOT in the tracker.

### Retry Failed Documents
```bash
python3 incremental_indexer.py --retry-failed
```

Retries documents that previously failed.

### View Tracker Details
```bash
python3 index_tracker.py
```

Shows detailed statistics and sample files.

---

## Files

| File | Purpose |
|------|---------|
| [index_tracker.py](index_tracker.py) | Manages S3-based tracking of processed documents |
| [incremental_indexer.py](incremental_indexer.py) | Processes only new documents not in tracker |
| [INCREMENTAL_INDEXING_GUIDE.md](INCREMENTAL_INDEXING_GUIDE.md) | Complete documentation with examples |

---

## How It Works

### 1. Tracker File in S3

Location: `s3://usaid-processed-files/index_tracker/processed_files.json`

```json
{
  "version": "1.0",
  "last_updated": "2025-01-15T14:30:00Z",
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
      "error": "Download failed"
    }
  },
  "index_names": {
    "metadata": "usaid-metadata-prod",
    "dense": "usaid-dense-prod",
    "sparse": "usaid-sparse-prod"
  }
}
```

### 2. Incremental Processing

```
┌─────────────────────┐
│   List S3 Docs      │  5,312 documents
└──────────┬──────────┘
           │
           ▼
┌─────────────────────┐
│  Download Tracker   │  5,247 already processed
└──────────┬──────────┘
           │
           ▼
┌─────────────────────┐
│   Find New Docs     │  65 new documents
└──────────┬──────────┘
           │
           ▼
┌─────────────────────┐
│  Process New Only   │  Process 65 (not 5,312!)
└──────────┬──────────┘
           │
           ▼
┌─────────────────────┐
│  Update Tracker     │  Upload to S3
└─────────────────────┘
```

---

## Workflows

### Daily Updates (Recommended)

```bash
# Upload new documents to S3
aws s3 cp new_document.pdf s3://usaid-processed-files/docs/

# Process only new documents
python3 incremental_indexer.py
```

### First Time Setup

```bash
# 1. Run full indexer (creates tracker)
python3 simple_index_creator.py

# 2. Verify tracker was created
python3 index_tracker.py

# 3. For future updates, use incremental indexer
python3 incremental_indexer.py
```

### Monitor and Maintain

```bash
# Check status daily
python3 incremental_indexer.py --stats-only

# If failures occur, retry
python3 incremental_indexer.py --retry-failed

# Backup tracker monthly
aws s3 cp \
  s3://usaid-processed-files/index_tracker/processed_files.json \
  s3://usaid-processed-files/index_tracker/backups/$(date +%Y%m%d).json
```

---

## Benefits

### Time Savings

**Full Re-index**: 5,247 documents × 0.85s = ~70 minutes

**Incremental Update**: 65 new documents × 0.85s = ~9 minutes

**Savings**: 87% faster! ⚡

### Cost Savings

**Full Re-index**: 5,247 docs × $0.042 = ~$222

**Incremental Update**: 65 docs × $0.042 = ~$3

**Savings**: 99% cheaper! 💰

### Other Benefits

- ✅ Survives crashes (tracker persisted in S3)
- ✅ Easy to retry failed documents
- ✅ Multiple machines can share tracker
- ✅ Audit trail of all processed documents
- ✅ Transparent progress tracking

---

## Configuration

Add to `.env`:

```bash
# Tracker location in S3
S3_TRACKER_KEY=index_tracker/processed_files.json

# Production indexes
DENSE_INDEX_NAME=usaid-dense-prod
SPARSE_INDEX_NAME=usaid-sparse-prod
METADATA_INDEX_NAME=usaid-metadata-prod
```

---

## Troubleshooting

### "No existing tracker found"
- First time? Run full indexer: `python3 simple_index_creator.py`
- Tracker deleted? Rebuild from scratch

### "All documents already processed"
- No new documents in S3 (this is normal)
- Add documents to S3 first

### "Failed documents not retrying"
- Use: `python3 incremental_indexer.py --retry-failed`

### "Tracker out of sync"
- Delete tracker: `aws s3 rm s3://bucket/index_tracker/processed_files.json`
- Rebuild: `python3 simple_index_creator.py`

---

## Example Output

```bash
$ python3 incremental_indexer.py --stats-only

================================================================================
INCREMENTAL INDEXER - Only Process New Documents
================================================================================

📥 Downloading tracker from s3://usaid-processed-files/index_tracker/...
✓ Tracker loaded:
  - Last updated: 2025-01-15T14:30:00Z
  - Total processed: 5,247 files
  - Index names:
    • Metadata: usaid-metadata-prod
    • Dense: usaid-dense-prod
    • Sparse: usaid-sparse-prod

📁 Listing all documents from s3://usaid-processed-files/docs/
✓ Found 5,312 total documents in S3

🔍 Finding new documents...

📊 Document Analysis:
  Total in S3:        5,312 documents
  Already processed:  5,247 documents
  New to process:     65 documents

Sample new documents (showing first 10):
  • docs/agriculture/2025_kenya_farming.pdf
    Size: 245,821 bytes
    Last modified: 2025-01-15 09:15:00+00:00
  • docs/education/tanzania_schools_2025.pdf
    Size: 389,442 bytes
    Last modified: 2025-01-15 09:20:00+00:00
  ...
```

---

## For More Details

See [INCREMENTAL_INDEXING_GUIDE.md](INCREMENTAL_INDEXING_GUIDE.md) for:
- Complete architecture documentation
- API reference
- Advanced workflows
- Performance tuning
- Best practices

---

**Ready to use!** 🚀

Start with: `python3 incremental_indexer.py --stats-only`
