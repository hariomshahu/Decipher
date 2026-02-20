# Simplified USAID RAG System

## 🎯 Overview

A streamlined RAG (Retrieval-Augmented Generation) system for USAID documents with **7 essential metadata fields** and **hybrid search** combining document-level and chunk-level retrieval.

## 📋 System Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    USAID Documents (S3)                          │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  PHASE 1: Metadata Extraction (simple_metadata_extractor.py)    │
│  Extract 9 fields:                                               │
│    1. title                                                      │
│    2. region (raw)                                               │
│    3. country (raw)                                              │
│    4. summary (rich, 100-200 words)                              │
│    5. keywords (15-20 terms)                                     │
│    6. fiscal_year (raw)                                          │
│    7. document_date (raw)                                        │
│    8. sectors (raw list)                                         │
│    9. target_beneficiaries (raw list)                            │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  PHASE 2: Taxonomy Mapping (simple_taxonomy_mapper.py)           │
│  Standardize 6 fields:                                           │
│    • region → Standard USAID regions                             │
│    • country → Official country names                            │
│    • sectors → Standard development sectors                      │
│    • target_beneficiaries → Standard categories                  │
│    • fiscal_year → FY#### format                                 │
│    • document_date → ISO format (YYYY, YYYY-MM, or YYYY-MM-DD)   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  PHASE 3: Index Creation (simple_index_creator.py)               │
│                                                                   │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  Metadata Index (Document-Level)                        │   │
│  │  • 1 vector per document                                │   │
│  │  • Embedding of: summary + keywords + context           │   │
│  │  • Metadata: region, country, sectors, beneficiaries    │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                   │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  Dense Index (Chunk-Level Semantic)                     │   │
│  │  • Semantic chunking (300 words, 50 overlap)            │   │
│  │  • Titan v2 embeddings (1024-dim)                       │   │
│  │  • Context headers in chunks                            │   │
│  │  • Metadata filters available                           │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                   │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  Sparse Index (Chunk-Level BM25)                        │   │
│  │  • Same chunking as dense                               │   │
│  │  • Pinecone sparse-english-v0                           │   │
│  │  • Metadata filters available                           │   │
│  └─────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  PHASE 4: Hybrid Retrieval (hybrid_retriever.py)                 │
│                                                                   │
│  Query ──┬──► Metadata Index  ──► Top 20 docs ──┐               │
│          │                                        │               │
│          ├──► Dense Index     ──► Top 20 chunks ─┤               │
│          │    (with filters)                      │               │
│          │                                        │               │
│          └──► Sparse Index    ──► Top 20 chunks ─┤               │
│               (with filters)                      │               │
│                                                   │               │
│                           ┌───────────────────────┘               │
│                           ▼                                       │
│                    ┌──────────────┐                               │
│                    │   Reranking  │                               │
│                    └──────────────┘                               │
│                           │                                       │
│                           ▼                                       │
│                ┌──────────────────────┐                           │
│                │ Reciprocal Rank      │                           │
│                │ Fusion (RRF)         │                           │
│                └──────────────────────┘                           │
│                           │                                       │
│                           ▼                                       │
│                    Top K Results                                  │
└─────────────────────────────────────────────────────────────────┘
```

## 🚀 Quick Start

### 1. Setup Environment

```bash
# Install dependencies
pip install boto3 groq pinecone python-dotenv tqdm

# Configure .env file
cat > .env << EOF
# S3 Configuration
S3_BUCKET=your-bucket-name
S3_PREFIX=documents/
S3_METADATA_PREFIX=metadata/

# API Keys
GROQ_API_KEY=your-groq-api-key
PINECONE_API_KEY=your-pinecone-api-key

# AWS Configuration
AWS_REGION=us-east-1

# Index Names
METADATA_INDEX_NAME=usaid-metadata
DENSE_INDEX_NAME=usaid-dense
SPARSE_INDEX_NAME=usaid-sparse

# Models
GROQ_MODEL=llama-3.3-70b-versatile
EOF
```

### 2. Extract Metadata

```bash
# Extract metadata from all documents
python simple_metadata_extractor.py

# Or process only first 10 files for testing
python simple_metadata_extractor.py --max-files 10

# Reprocess all existing metadata
python simple_metadata_extractor.py --reprocess-all
```

**Output**: Creates `metadata/*.metadata.json` files in S3

### 3. Map to Standard Taxonomy

```bash
# Discover unique values and create AI-powered mappings
python simple_taxonomy_mapper.py

# This will:
# 1. Discover all unique values in metadata
# 2. Use AI to map them to standard taxonomies
# 3. Save mappings to simple_taxonomy_mappings.json
# 4. Ask if you want to apply mappings to all metadata
```

**Output**: Updates metadata files with standardized values

### 4. Create Pinecone Indexes

```bash
# Create and populate all 3 indexes
python simple_index_creator.py

# This will:
# 1. Create metadata, dense, and sparse indexes
# 2. Process all documents
# 3. Generate embeddings
# 4. Upload to Pinecone
```

**Output**: 3 populated Pinecone indexes ready for queries

### 5. Query the System

```bash
# Run example queries
python hybrid_retriever.py

# Or use in your code:
from hybrid_retriever import HybridRetriever

retriever = HybridRetriever()

# Simple query
results = retriever.retrieve(
    query="What are the impacts of agricultural programs in Kenya?",
    top_k=10
)

# Query with filters
results = retriever.retrieve(
    query="education initiatives for youth",
    filters={
        'region': 'Sub-Saharan Africa',
        'sectors': ['Education'],
        'fiscal_year': 'FY2024'
    },
    top_k=10
)
```

## 📊 Metadata Fields

### Essential Fields (9)

| Field | Type | Description | Example |
|-------|------|-------------|---------|
| `title` | string | Document title | "Kenya Agriculture Impact Evaluation 2024" |
| `region` | string | Geographic region (standardized) | "Sub-Saharan Africa" |
| `country` | **array** | Countries mentioned (standardized) | ["Kenya", "Tanzania"] |
| `summary` | string | **Rich summary (200-500 words)** | "This evaluation assesses..." |
| `keywords` | array | **20-30 relevant keywords** | ["agriculture", "smallholder", "food security"] |
| `fiscal_year` | string | Fiscal year (standardized) | "FY2024" |
| `document_date` | string | Publication date (standardized) | "1997", "2024-03", "2024-05-15" |
| `sectors` | array | Development sectors (standardized) | ["Agriculture & Food Security"] |
| `target_beneficiaries` | array | Beneficiary categories (standardized) | ["Farmers", "Women"] |
| `s3_key` | string | Source file location (auto-added) | "documents/file.txt" |

**Note:** Summary size increased to 200-500 words to maximize metadata index embedding quality. The metadata index embedding combines summary + keywords + sectors + countries + beneficiaries into a single rich vector for document-level semantic search. All tracking fields (extraction_date, extraction_model, taxonomy_standardized) have been removed to keep metadata minimal.

### Standard Taxonomies

#### Regions
- Sub-Saharan Africa
- Middle East & North Africa
- Asia & Pacific
- Latin America & Caribbean
- Europe & Eurasia
- Global
- Multi-Regional

#### Sectors
- Agriculture & Food Security
- Democracy & Governance
- Economic Growth & Trade
- Education
- Environment & Climate Change
- Gender Equality & Women's Empowerment
- Global Health
- Humanitarian Assistance
- Water & Sanitation
- Energy
- Infrastructure Development
- Conflict Prevention & Stabilization
- Cross-Sectoral

#### Target Beneficiaries
- Women
- Youth
- Children
- Farmers
- Small Businesses
- Rural Communities
- Urban Communities
- Refugees
- Internally Displaced Persons
- People with Disabilities
- Marginalized Groups
- General Population
- Local Government
- Civil Society Organizations
- Private Sector

## 🔍 Query Examples

### Basic Query
```python
results = retriever.retrieve(
    query="water sanitation projects",
    top_k=10
)
```

### Geographic Filter
```python
results = retriever.retrieve(
    query="health programs",
    filters={'region': 'Sub-Saharan Africa'},
    top_k=10
)
```

### Multi-Filter Query
```python
results = retriever.retrieve(
    query="women empowerment initiatives",
    filters={
        'country': 'Kenya',  # Single country (will match docs containing Kenya)
        'sectors': ['Gender Equality & Women\'s Empowerment'],
        'target_beneficiaries': ['Women'],
        'fiscal_year': 'FY2024'
    },
    top_k=10
)
```

### Multi-Country Filter
```python
results = retriever.retrieve(
    query="cross-border trade initiatives",
    filters={
        'country': ['Kenya', 'Tanzania', 'Uganda'],  # Multiple countries (match any)
        'sectors': ['Economic Growth & Trade']
    },
    top_k=10
)
```

### Sector-Specific Query
```python
results = retriever.retrieve(
    query="climate change adaptation strategies",
    filters={
        'sectors': ['Environment & Climate Change', 'Agriculture & Food Security']
    },
    top_k=10
)
```

## 🎯 Retrieval Strategy

### 1. Metadata Index Search
- **Purpose**: Find relevant documents at document-level
- **Top K**: 20 documents
- **Embedding**: Summary + keywords + geographic/sector context
- **Weight**: 2x in RRF (higher priority)

### 2. Dense Index Search
- **Purpose**: Semantic similarity at chunk-level
- **Top K**: 20 chunks
- **Embedding**: Titan v2 (1024-dim)
- **Features**: Context headers, metadata filters

### 3. Sparse Index Search
- **Purpose**: Exact keyword matching (BM25)
- **Top K**: 20 chunks
- **Model**: Pinecone sparse-english-v0
- **Features**: Metadata filters

### 4. Reranking
- Normalize scores for each result set
- Sort by relevance

### 5. Reciprocal Rank Fusion (RRF)
- Combine document-level and chunk-level results
- Formula: `score = Σ 1/(k + rank)`
- Document-level results get 2x weight
- Final top K results returned

## 📈 Performance Tips

### For Better Extraction
1. Use `--max-files` for testing before full run
2. Check `stats['no_summary']` - indicates weak summaries
3. Review `stats['no_region']` - may need better prompting

### For Better Retrieval
1. **Use filters**: Dramatically improves relevance
2. **Combine filters**: region + sector + beneficiaries
3. **Adjust top_k**: Balance between recall and precision
4. **Monitor RRF scores**: Scores > 0.1 are usually relevant

### For Faster Processing
1. Process documents in batches
2. Use batch upserts (50 vectors at a time)
3. Enable parallel processing for large datasets
4. Cache taxonomy mappings

## 🛠️ Troubleshooting

### Metadata Extraction Issues
```bash
# Check extraction stats
python simple_metadata_extractor.py --max-files 5

# Look for:
# - Failed extractions (JSON parsing errors)
# - Missing summaries (fallback used)
# - Missing regions/countries (indicates prompt issues)
```

### Taxonomy Mapping Issues
```bash
# Review discovered values
python simple_taxonomy_mapper.py

# Check mappings in simple_taxonomy_mappings.json
# Look for 'unknown' mappings - may need manual review
```

### Index Creation Issues
```bash
# Check if metadata is standardized
# Look for 'taxonomy_standardized': true in metadata files

# Verify indexes exist
from pinecone import Pinecone
pc = Pinecone(api_key='your-key')
print(pc.list_indexes())
```

### Query Issues
```bash
# Test with simple query first
python hybrid_retriever.py

# Check debug output:
# - metadata_results: Should be > 0
# - dense_results: Should be > 0
# - sparse_results: Should be > 0

# If all zero, check filters are valid
```

## 📁 File Structure

```
new-rag/
├── simple_metadata_extractor.py    # Phase 1: Extract 7 fields
├── simple_taxonomy_mapper.py       # Phase 2: Map to taxonomies
├── simple_index_creator.py         # Phase 3: Create 3 indexes
├── hybrid_retriever.py             # Phase 4: Hybrid search
├── simple_taxonomy_mappings.json   # AI-generated mappings
├── .env                            # Configuration
└── README_SIMPLIFIED.md            # This file
```

## 🎓 Key Improvements Over Previous System

| Aspect | Old System | New System |
|--------|-----------|------------|
| Metadata fields | 23 fields | 7 essential fields |
| Complexity | High | Low |
| Extraction time | Slow | Fast |
| Taxonomy mapping | Manual | AI-powered |
| Retrieval strategy | Unclear | Clear hybrid approach |
| Filtering | Complex | Simple & effective |
| Maintenance | Difficult | Easy |

## 🚀 Next Steps

1. **Test with your data**: Run through the 4 phases
2. **Review mappings**: Check `simple_taxonomy_mappings.json`
3. **Query examples**: Try different filter combinations
4. **Monitor quality**: Track retrieval relevance
5. **Iterate**: Adjust prompts and taxonomies as needed

## 📞 Support

For issues or questions:
1. Check troubleshooting section above
2. Review debug output from each script
3. Verify .env configuration
4. Test with small dataset first (--max-files 10)

---

**Built with**: Groq (Llama 3.3), Amazon Titan v2, Pinecone, AWS S3

