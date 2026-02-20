# Metadata Fields Explained

## 📊 Essential Fields (8 Total)

These are the **core fields** used for search, filtering, and system operation:

| Field | Type | Size | Purpose |
|-------|------|------|---------|
| `title` | string | - | Document identification |
| `region` | string | - | Geographic filtering (single region) |
| `country` | array | up to 10 | Geographic filtering (multiple countries) |
| `summary` | string | **200-500 words** | Primary semantic search content |
| `keywords` | array | **20-30 terms** | Concept matching & semantic enrichment |
| `fiscal_year` | string | - | Temporal filtering |
| `document_date` | string | - | Publication date for temporal filtering |
| `sectors` | array | up to 10 | Sector-based filtering |
| `target_beneficiaries` | array | up to 10 | Beneficiary-based filtering |
| `s3_key` | string | - | Source file location (auto-added) |

**Note**: All tracking/audit fields (extraction_date, extraction_model, taxonomy_standardized, etc.) have been **removed** to keep metadata clean and minimal.

---

## 📈 Metadata Index Embedding Strategy

The **metadata index** creates one vector per document by combining:

```
Embedding Input = 
  Title (repeated 2x for weight) +
  Region +
  Countries (up to 10, repeated 2x) +
  Fiscal Year +
  Sectors (repeated 2x) +
  Target Beneficiaries (repeated 2x) +
  Summary (up to 5000 chars, core content) +
  Keywords (up to 30)
```

### Why This Approach?

1. **Comprehensive representation**: Single vector captures full document context
2. **Semantic filtering**: Find relevant docs before chunk-level search
3. **Efficiency**: Search 1 vector per doc vs hundreds of chunk vectors
4. **Rich context**: Summary + keywords + metadata all contribute

### Token Limits

- **Titan v2**: 8192 tokens (~6000 words or ~30K chars)
- **Our limit**: 25,000 chars (safe margin)
- **Typical usage**: 2000-8000 chars per document

---

## 🎯 Summary Size Increase

### Before
- **Size**: 100-200 words (~600-1200 chars)
- **Limit**: 2000 chars

### After ✅
- **Size**: 200-500 words (~1200-3000 chars)
- **Limit**: 5000 chars
- **Rationale**: 
  - Maximizes metadata embedding quality
  - Single vector contains full document context
  - Better semantic search at document level
  - Reduces need to search chunks for overview

### Example Summary (Your Sao Tome Document)

Your summary is **718 chars** (~120 words):
```
"The Sao Tome and Principe Crop Production and Diversification Project, 
Phase II, aims to support the Government of Sao Tome and Principe's goal 
of achieving food self-sufficiency. The project, funded by USAID, includes 
activities such as land clearing, training, commodity procurement, and 
technical assistance for the production of corn and cowpeas. However, the 
evaluation team found that the project's original outputs were overestimated, 
and the difficulties of working in Sao Tome were underestimated. The project 
is also deemed inappropriate according to USAID's project development criteria, 
particularly in supporting private enterprise and assisting the poorest 
beneficiaries. The evaluation team recommends that all parties work together 
to prepare the Government of Sao Tome and Principe for post-USAID project 
management and that USAID conduct an orderly phase-out of activities."
```

**With new limits**, AI can extract up to **5000 chars** (~800 words), allowing for:
- More detailed project description
- Key findings included
- Recommendations included
- Context and background
- Results and outcomes

---

## 📊 Keywords Increase

### Before
- **Count**: 15-20 keywords

### After ✅
- **Count**: 20-30 keywords
- **Rationale**:
  - More concepts captured
  - Better semantic matching
  - Richer metadata embedding
  - Improved recall

### Your Example Keywords (13 keywords)
```json
[
  "Crop Production",
  "Diversification",
  "Sao Tome and Principe",
  "USAID",
  "Food Self-Sufficiency",
  "Land Clearing",
  "Training",
  "Commodity Procurement",
  "Technical Assistance",
  "Corn",
  "Cowpeas",
  "Agriculture",
  "Sub-Saharan Africa"
]
```

**With new limits**, can extract up to **30 keywords**, potentially adding:
- "Phase-out"
- "Project Management"
- "Government Capacity"
- "Evaluation"
- "Private Enterprise"
- "Beneficiaries"
- etc.

---

## 🔄 Reprocessing Recommendations

### Do You Need to Reprocess?

**If current summaries are good (like yours)**: 
- ✅ No need to reprocess
- Your 718-char summary is already excellent

**If you want RICHER summaries**:
- Reprocess with: `python simple_metadata_extractor.py --reprocess-all`
- AI will now extract 200-500 word summaries (2-4x more detail)

### What Will Improve?

1. **More detailed summaries**
   - Key findings included in summary
   - Recommendations included
   - More context

2. **More keywords**
   - Up to 30 instead of 20
   - Better concept coverage

3. **Richer metadata embeddings**
   - Better document-level search
   - More context in single vector

---

## 💾 Storage Impact

### Before
- Metadata file: ~2-3 KB per document
- Summary: ~1000 chars

### After
- Metadata file: ~4-6 KB per document (+50-100%)
- Summary: up to 5000 chars

**For 1000 documents**: +2-3 MB total (negligible)

---

## ✅ Summary

| Aspect | Before | After | Impact |
|--------|--------|-------|--------|
| Summary size | 100-200 words | 200-500 words | 🟢 Richer content |
| Summary limit | 2000 chars | 5000 chars | 🟢 2.5x capacity |
| Keywords | 15-20 | 20-30 | 🟢 Better coverage |
| Metadata embedding | 7K chars max | 25K chars max | 🟢 Comprehensive |
| Search quality | Good | Excellent | 🟢 More context |
| Storage | ~3KB/doc | ~5KB/doc | 🟡 +66% (minimal) |

**Recommendation**: Reprocess for maximum quality, or keep current if summaries are already good (like your Sao Tome example).

