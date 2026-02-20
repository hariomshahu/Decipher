# Quick Reference - Large Scale Processing

## 🚀 Common Commands

### Test & Verify (Start Here)
```bash
# Test with 1,000 documents
python simple_metadata_extractor_scale.py --max-files 1000

# Check what's remaining
python report_unprocessed.py

# View sample extracted metadata
aws s3 cp s3://your-bucket/metadata/sample.txt.metadata.json -
```

### Full Scale Processing
```bash
# Extract metadata (100K docs, ~4-6 hours)
python simple_metadata_extractor_scale.py --workers 5

# Map taxonomy (~15-30 mins)
python simple_taxonomy_mapper_scale.py

# Create indexes
python recreate_indexes.py
python simple_index_creator.py
```

### Monitoring
```bash
# One-time progress check
python progress_monitor.py

# Live monitoring (updates every 30s)
python progress_monitor.py --watch

# Check unprocessed documents
python report_unprocessed.py

# View failed documents
cat checkpoints/failed_documents.json | python -m json.tool
```

### Resume & Retry
```bash
# Resume from checkpoint (automatic)
python simple_metadata_extractor_scale.py --workers 5

# Force reprocess all documents
python simple_metadata_extractor_scale.py --reprocess-all

# Reset checkpoint and start fresh
python simple_metadata_extractor_scale.py --reset-checkpoint

# Process specific batch
python simple_metadata_extractor_scale.py --max-files 10000
```

### Performance Tuning
```bash
# Conservative (fewer workers, slower but safer)
python simple_metadata_extractor_scale.py --workers 3

# Recommended (default, balanced)
python simple_metadata_extractor_scale.py --workers 5

# Aggressive (more workers, faster but more API load)
python simple_metadata_extractor_scale.py --workers 10

# Single-threaded (if rate limits are strict)
python simple_metadata_extractor_scale.py --workers 1
```

---

## 📁 Important Files

### Checkpoints
```
checkpoints/
├── metadata_extraction_checkpoint.json   # Progress tracking
├── taxonomy_mapping_checkpoint.json      # Mapping progress  
├── failed_documents.json                 # Failed docs + errors
├── unprocessed_documents.txt             # List of unprocessed
├── unprocessed_documents.json            # JSON format
├── taxonomy_mappings.json                # AI-generated mappings
└── progress_log.txt                      # Detailed log
```

### Scripts
```
simple_metadata_extractor_scale.py    # Enhanced metadata extraction
simple_taxonomy_mapper_scale.py       # Enhanced taxonomy mapping
progress_monitor.py                   # Real-time monitoring
report_unprocessed.py                 # Unprocessed docs report
simple_index_creator.py               # Index creation
hybrid_retriever.py                   # Query/retrieval
```

---

## 🔍 Troubleshooting Quick Checks

### Check Processing Status
```bash
# View checkpoint status
cat checkpoints/metadata_extraction_checkpoint.json | jq '.stats'

# Count processed documents
cat checkpoints/metadata_extraction_checkpoint.json | jq '.processed | length'

# View recent progress
tail -50 checkpoints/progress_log.txt

# Check cost so far
cat checkpoints/metadata_extraction_checkpoint.json | jq '.stats.total_cost'
```

### Check for Errors
```bash
# View failed documents
cat checkpoints/failed_documents.json | jq 'length'

# Group errors by type
cat checkpoints/failed_documents.json | jq -r '.[].error' | sort | uniq -c

# Show recent failures
cat checkpoints/failed_documents.json | jq '.[-10:]'
```

### Verify S3 Metadata
```bash
# Count metadata files
aws s3 ls s3://your-bucket/metadata/ --recursive | grep '.metadata.json' | wc -l

# Check a sample metadata file
aws s3 cp s3://your-bucket/metadata/sample.txt.metadata.json - | python -m json.tool
```

---

## 💰 Cost Tracking

### View Real-Time Costs
```bash
# From checkpoint
cat checkpoints/metadata_extraction_checkpoint.json | jq '.stats | {
  total_cost: .total_cost,
  input_tokens: .total_input_tokens,
  output_tokens: .total_output_tokens,
  processed: .processed
}'

# Cost per document
python -c "
import json
with open('checkpoints/metadata_extraction_checkpoint.json') as f:
    data = json.load(f)
    cost = data['stats']['total_cost']
    processed = data['stats']['processed']
    if processed > 0:
        print(f'Cost per doc: \${cost/processed:.4f}')
        print(f'Estimated for 100K: \${(cost/processed)*100000:.2f}')
"
```

---

## 🎯 Common Scenarios

### Scenario 1: First Time Processing
```bash
# Step 1: Test
python simple_metadata_extractor_scale.py --max-files 1000

# Step 2: Verify quality
aws s3 ls s3://bucket/metadata/ | head -10

# Step 3: Check report
python report_unprocessed.py

# Step 4: Full scale
python simple_metadata_extractor_scale.py --workers 5
```

### Scenario 2: Resume After Interruption
```bash
# Just run again - automatic resume!
python simple_metadata_extractor_scale.py --workers 5

# Check what's remaining
python report_unprocessed.py
```

### Scenario 3: High Failure Rate
```bash
# Check error types
cat checkpoints/failed_documents.json | jq -r '.[].error' | sort | uniq -c

# Reduce workers to avoid rate limits
python simple_metadata_extractor_scale.py --workers 3

# Or process in smaller batches
python simple_metadata_extractor_scale.py --max-files 5000
```

### Scenario 4: Process in Batches (Safest)
```bash
# Batch 1: First 5K
python simple_metadata_extractor_scale.py --max-files 5000
python report_unprocessed.py

# Batch 2: Next 5K (automatic)
python simple_metadata_extractor_scale.py --max-files 10000
python report_unprocessed.py

# Continue until done...
```

---

## 📊 Expected Performance (100K docs)

| Workers | Time | Success Rate | Cost |
|---------|------|--------------|------|
| 3 | ~8 hours | 98%+ | ~$222 |
| 5 (recommended) | ~4-6 hours | 98%+ | ~$222 |
| 10 | ~3-4 hours | 95-98% | ~$222 |

---

## ⚡ Quick Tips

1. **Always test with 1,000 docs first**
2. **Monitor in separate terminal** (`progress_monitor.py --watch`)
3. **Check reports regularly** (`report_unprocessed.py`)
4. **Backup checkpoints** before major changes
5. **Resume is automatic** - just run the same command again
6. **Use `--workers 5`** as default (good balance)
7. **Failed docs can be retried** with `--reprocess-all`

---

## 🆘 Get Help

### View detailed logs
```bash
cat checkpoints/progress_log.txt
```

### Check system resources
```bash
# CPU/Memory
top

# Disk space
df -h

# Network
netstat -an | grep ESTABLISHED | wc -l
```

### Test single document (debug)
```bash
# Use original script for debugging
python simple_metadata_extractor.py
```

---

## 📞 Support Checklist

If something goes wrong:

- [ ] Check `progress_monitor.py` output
- [ ] View `failed_documents.json`
- [ ] Check `progress_log.txt`
- [ ] Verify S3 credentials/permissions
- [ ] Check Groq API key/limits
- [ ] Test with single document
- [ ] Reduce workers if rate limits hit
- [ ] Check network connectivity

---

## ✅ Success Criteria

After processing 100K documents, you should have:

- ✅ ~98,000+ successfully processed (98%+ success rate)
- ✅ ~2,000 or fewer failures (< 2%)
- ✅ All metadata files in S3 (`s3://bucket/metadata/`)
- ✅ Checkpoint shows completion
- ✅ Total cost: ~$222
- ✅ Processing time: ~4-6 hours

---

## 🎉 Next Steps After Completion

```bash
# 1. Verify all processed
python report_unprocessed.py

# 2. Map taxonomy
python simple_taxonomy_mapper_scale.py

# 3. Create indexes
python recreate_indexes.py
python simple_index_creator.py

# 4. Test retrieval
python hybrid_retriever.py
```

**You're ready for production! 🚀**



