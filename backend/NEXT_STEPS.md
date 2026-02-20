# 🚀 Next Steps: Complete Your RAG Pipeline

You've completed the taxonomy mapping! Here's what to do next:

---

## **Step 1: Apply Perfect Mappings to S3 Metadata** ✅

Apply your `taxonomy_mappings_perfect.json` to all metadata files in S3:

```bash
cd /home/ec2-user/new-rag
python3 apply_perfect_mappings.py
```

**What this does:**
- ✅ Loads `checkpoints/taxonomy_mappings_perfect.json`
- ✅ Applies mappings to all metadata files in S3
- ✅ Handles `fiscal_year` as array (including year ranges)
- ✅ Standardizes `document_date` format
- ✅ Cleans arrays (removes 'unknown', filters field names)

**Expected output:**
```
=== APPLY PERFECT TAXONOMY MAPPINGS ===
📂 Loading perfect mappings...
✓ Loaded mappings:
   country: 1464 mappings
   target_beneficiaries: 43514 mappings
   region: 525 mappings
   sectors: 8641 mappings
   fiscal_year: 2119 mappings

📝 Applying PERFECT mappings to S3 metadata...
✓ Found X metadata files
✓ Successfully updated: X
```

---

## **Step 2: Create/Recreate Pinecone Indexes** 🏗️

After applying mappings, create the three Pinecone indexes:

```bash
python3 simple_index_creator.py
```

**What this does:**
- ✅ Creates 3 Pinecone indexes:
  - **Metadata Index**: Document-level embeddings (for routing/filtering)
  - **Dense Index**: Chunk-level semantic embeddings (dense vector search)
  - **Sparse Index**: Chunk-level keyword embeddings (sparse vector search)
- ✅ Uses updated metadata with perfect mappings
- ✅ Handles `fiscal_year` as array
- ✅ Includes all 9 metadata fields

**Expected output:**
```
=== Creating Three Pinecone Indexes ===
✓ Metadata Index: usaid-metadata-demo
✓ Dense Index: usaid-dense-demo
✓ Sparse Index: usaid-sparse-demo

📊 Metadata filtering available:
  • region (string): 'Sub-Saharan Africa', 'Asia & Pacific', etc.
  • country (array): ['Kenya'], ['Brazil', 'Peru'], etc. - use $in operator
  • fiscal_year (array): ['FY2024'], ['FY2023', 'FY2024'], etc. - use $in operator
  • sectors (array): use $in operator
  • target_beneficiaries (array): use $in operator
```

---

## **Step 3: Test Hybrid Retrieval** 🔍

Test your hybrid retrieval system:

```bash
python3 hybrid_retriever.py
```

**What this does:**
- ✅ Tests the hybrid retrieval flow:
  1. Metadata index search (top 20 docs)
  2. Dense + sparse search with filters (top 20 chunks each)
  3. Reranking
  4. Fusion using Reciprocal Rank Fusion (RRF)
- ✅ Shows example queries with filters

**Example query:**
```python
retriever = HybridRetriever()
results = retriever.retrieve(
    query="Development Project that have help Nicaraguans",
    filters={
        'country': 'Nicaragua',
        'fiscal_year': ['FY1996', 'FY1997'],  # Array support!
        'target_beneficiaries': ["Local Government"]
    },
    top_k=5
)
```

---

## **📊 Summary of Your Pipeline:**

```
1. Metadata Extraction ✅
   └─> simple_metadata_extractor_scale.py
       └─> Extracts 9 fields (title, region, country, summary, keywords, 
           fiscal_year [ARRAY], document_date, sectors, target_beneficiaries)

2. Taxonomy Mapping ✅
   └─> create_perfect_mappings.py → taxonomy_mappings_perfect.json
       └─> Manual review → Perfect mappings

3. Apply Mappings ⏳ (NEXT)
   └─> apply_perfect_mappings.py
       └─> Updates all S3 metadata files

4. Create Indexes ⏳ (NEXT)
   └─> simple_index_creator.py
       └─> Creates 3 Pinecone indexes

5. Hybrid Retrieval ⏳ (NEXT)
   └─> hybrid_retriever.py
       └─> Metadata + Dense + Sparse → Rerank → Fusion
```

---

## **⚠️ Important Notes:**

### **Before Running Step 1:**
- ✅ Make sure `.env` is configured with:
  - `S3_BUCKET`
  - `S3_METADATA_PREFIX`
  - `AWS_REGION`
  - `PINECONE_API_KEY`
  - `PINECONE_ENVIRONMENT`

### **Before Running Step 2:**
- ⚠️ **If indexes already exist**, they will be **deleted and recreated**
- 💰 **Cost warning**: Creating indexes can be expensive for large datasets
- ⏱️ **Time**: Can take hours for 100K+ documents

### **After Step 2:**
- ✅ Your indexes are ready for production use!
- ✅ All metadata is standardized and filterable
- ✅ `fiscal_year` supports arrays (multi-year documents)

---

## **🔧 Troubleshooting:**

### **If Step 1 fails:**
- Check S3 bucket permissions
- Verify metadata files exist
- Check `.env` configuration

### **If Step 2 fails:**
- Check Pinecone API key
- Verify index names don't conflict
- Check AWS credentials for Bedrock (Titan embeddings)

### **If Step 3 fails:**
- Verify indexes exist in Pinecone
- Check filter syntax (use arrays for fiscal_year, country, etc.)
- Verify metadata format matches expected schema

---

## **📈 Performance Tips:**

1. **For large datasets (100K+ docs):**
   - Run `apply_perfect_mappings.py` with checkpointing (already implemented)
   - Monitor S3 costs
   - Consider running index creation in batches

2. **For testing:**
   - Start with a small subset of documents
   - Test retrieval before full index creation

3. **For production:**
   - Monitor Pinecone index size
   - Set up alerts for index health
   - Track retrieval performance

---

## **✅ You're Ready!**

Run these commands in order:

```bash
# Step 1: Apply mappings
python3 apply_perfect_mappings.py

# Step 2: Create indexes
python3 simple_index_creator.py

# Step 3: Test retrieval
python3 hybrid_retriever.py
```

Good luck! 🚀



