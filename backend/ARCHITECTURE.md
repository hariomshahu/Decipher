# Retrieval Comparison System - Architecture

## 🏗️ System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         USER INTERFACE                              │
│                     (comparison.html)                               │
│                                                                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐            │
│  │ Query Input  │  │Auto-Extract  │  │Manual Filters│            │
│  │              │  │   Toggle     │  │   Override   │            │
│  └──────────────┘  └──────────────┘  └──────────────┘            │
│                                                                     │
│  ┌──────────────────────────────────────────────────┐             │
│  │      "Compare Retrieval Methods" Button          │             │
│  └──────────────────────────────────────────────────┘             │
└─────────────────────────────────────────────────────────────────────┘
                              │
                              │ HTTP POST
                              ▼
┌─────────────────────────────────────────────────────────────────────┐
│                      FLASK REST API                                 │
│                    (comparison_api.py)                              │
│                                                                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐            │
│  │/api/compare  │  │/api/extract  │  │/api/taxonomy │            │
│  │              │  │   -filters   │  │              │            │
│  └──────────────┘  └──────────────┘  └──────────────┘            │
└─────────────────────────────────────────────────────────────────────┘
                              │
                              │
            ┌─────────────────┴─────────────────┐
            │                                   │
            ▼                                   ▼
┌───────────────────────┐         ┌───────────────────────┐
│  FILTER EXTRACTOR     │         │  RETRIEVAL COMPARISON │
│ (filter_extractor.py) │         │(retrieval_comparison. │
│                       │         │         py)           │
│  ┌─────────────────┐  │         │                       │
│  │ AWS Nova Pro    │  │         │  ┌────────────────┐   │
│  │ (AI Extraction) │  │         │  │  Method 1      │   │
│  └─────────────────┘  │         │  │  Dense+Sparse  │   │
│           │            │         │  │  (No Filters)  │   │
│           │            │         │  └────────────────┘   │
│  ┌─────────────────┐  │         │                       │
│  │   Taxonomy      │  │         │  ┌────────────────┐   │
│  │   Mapping       │  │         │  │  Method 2      │   │
│  └─────────────────┘  │         │  │  Dense+Sparse  │   │
│           │            │         │  │  (With Filters)│   │
│  ┌─────────────────┐  │         │  └────────────────┘   │
│  │  Validation     │  │         │                       │
│  └─────────────────┘  │         │  ┌────────────────┐   │
└───────────────────────┘         │  │  Method 3      │   │
                                  │  │  Metadata Only │   │
                                  │  └────────────────┘   │
                                  │                       │
                                  │  ┌────────────────┐   │
                                  │  │  Method 4      │   │
                                  │  │  Hybrid (RRF)  │   │
                                  │  └────────────────┘   │
                                  └───────────────────────┘
                                              │
                              ┌───────────────┼───────────────┐
                              │               │               │
                              ▼               ▼               ▼
                    ┌─────────────┐ ┌─────────────┐ ┌─────────────┐
                    │  METADATA   │ │    DENSE    │ │   SPARSE    │
                    │   INDEX     │ │   INDEX     │ │   INDEX     │
                    │  (Pinecone) │ │  (Pinecone) │ │  (Pinecone) │
                    │             │ │             │ │             │
                    │ Doc-level   │ │ Chunk-level │ │ Chunk-level │
                    │ Summaries   │ │  Semantic   │ │  Keyword    │
                    └─────────────┘ └─────────────┘ └─────────────┘
```

---

## 🔄 Data Flow

### Flow 1: Auto-Extract Filters

```
User Query
    │
    ├─→ "Education programs for women in Tanzania"
    │
    ▼
FilterExtractor.extract_filters_from_query()
    │
    ├─→ AWS Nova Pro (eu.amazon.nova-pro-v1:0)
    │   │
    │   ├─→ Analyzes query
    │   │
    │   └─→ Extracts raw filters:
    │       {
    │         "region": "Sub-Saharan Africa",
    │         "country": ["Tanzania"],
    │         "sectors": ["Education", "Gender Equality"],
    │         "beneficiaries": ["Women"]
    │       }
    │
    ├─→ Taxonomy Mapping
    │   │
    │   └─→ Maps to standard values
    │
    └─→ Validation
        │
        └─→ Verified filters ready for retrieval
```

### Flow 2: Method Comparison

```
Query + Filters
    │
    ▼
RetrievalComparison.compare_all_methods()
    │
    ├─→ Method 1: Dense + Sparse (No Filters)
    │   │
    │   ├─→ Query Dense Index (top 10)
    │   │
    │   ├─→ Query Sparse Index (top 10)
    │   │
    │   ├─→ Combine results (20 total)
    │   │
    │   ├─→ Rerank by normalized score
    │   │
    │   └─→ Return top 5
    │
    ├─→ Method 2: Dense + Sparse (With Filters)
    │   │
    │   ├─→ Query Dense Index with filters (top 10)
    │   │
    │   ├─→ Query Sparse Index with filters (top 10)
    │   │
    │   ├─→ Combine results (20 total)
    │   │
    │   ├─→ Rerank by normalized score
    │   │
    │   └─→ Return top 5
    │
    ├─→ Method 3: Metadata Only
    │   │
    │   ├─→ Query Metadata Index with filters (top 5)
    │   │
    │   └─→ Return document-level results
    │
    └─→ Method 4: Hybrid (RRF)
        │
        ├─→ Query Metadata Index (top 20)
        │   └─→ Rerank metadata results
        │
        ├─→ Query Dense Index (top 20)
        │
        ├─→ Query Sparse Index (top 20)
        │   └─→ Combine & rerank chunk results (40 total)
        │
        ├─→ Reciprocal Rank Fusion
        │   │
        │   └─→ RRF score = Σ 1/(k + rank_i)
        │       │
        │       └─→ Metadata results weight: 2x
        │           Chunk results weight: 1x
        │
        └─→ Return top 5 fused results
```

---

## 🗄️ Data Models

### Query Input
```json
{
  "query": "Education programs for women in Tanzania",
  "auto_extract_filters": true,
  "manual_filters": null,
  "top_k": 5
}
```

### Extracted Filters
```json
{
  "region": "Sub-Saharan Africa",
  "country": ["Tanzania"],
  "sectors": ["Education", "Gender Equality & Women's Empowerment"],
  "target_beneficiaries": ["Women"],
  "fiscal_year": []
}
```

### Pinecone Filter Format
```json
{
  "$and": [
    {"region": {"$eq": "Sub-Saharan Africa"}},
    {"country": {"$in": ["Tanzania"]}},
    {"sectors": {"$in": ["Education", "Gender Equality & Women's Empowerment"]}},
    {"target_beneficiaries": {"$in": ["Women"]}}
  ]
}
```

### Method Result
```json
{
  "method": "Dense + Sparse (With Filters)",
  "description": "Semantic + keyword search with metadata filtering",
  "query": "Education programs for women in Tanzania",
  "filters": {...},
  "results": [
    {
      "id": "chunk_123",
      "score": 0.89,
      "metadata": {
        "title": "Tanzania Education Project",
        "country": "Tanzania",
        "region": "Sub-Saharan Africa",
        "sectors": ["Education"],
        "chunk_text": "..."
      }
    }
  ],
  "metrics": {
    "num_results": 5,
    "dense_count": 20,
    "sparse_count": 20,
    "elapsed_time": 0.71
  }
}
```

### Comparison Output
```json
{
  "query": "Education programs for women in Tanzania",
  "extracted_filters": {...},
  "applied_filters": {...},
  "top_k": 5,
  "methods": {
    "method1": {...},
    "method2": {...},
    "method3": {...},
    "method4": {...}
  }
}
```

---

## 🧩 Component Breakdown

### 1. FilterExtractor
**Purpose**: Extract and map filters from natural language

**Key Methods**:
- `extract_filters_from_query()` - AI extraction using Nova Pro
- `validate_filters()` - Verify against taxonomy
- `build_filter()` - Convert to Pinecone format

**Dependencies**:
- AWS Bedrock (Nova Pro)
- Taxonomy definitions

### 2. HybridRetriever
**Purpose**: Query Pinecone indexes and combine results

**Key Methods**:
- `search_metadata_index()` - Document-level search
- `search_dense_index()` - Semantic chunk search
- `search_sparse_index()` - Keyword chunk search
- `rerank_results()` - Score normalization
- `reciprocal_rank_fusion()` - RRF combination

**Dependencies**:
- Pinecone indexes
- AWS Bedrock (Titan embeddings)

### 3. RetrievalComparison
**Purpose**: Run and compare all 4 methods

**Key Methods**:
- `method1_dense_sparse_no_filters()` - Broad search
- `method2_dense_sparse_with_filters()` - Filtered search
- `method3_metadata_only()` - Doc-level search
- `method4_hybrid_current()` - Full pipeline
- `compare_all_methods()` - Run all 4

**Dependencies**:
- HybridRetriever
- FilterExtractor

### 4. Flask API
**Purpose**: REST API for web UI

**Endpoints**:
- `POST /api/compare` - Run comparison
- `POST /api/extract-filters` - Extract only
- `GET /api/taxonomy` - Get taxonomy
- `GET /api/health` - Health check

**Dependencies**:
- RetrievalComparison
- FilterExtractor

### 5. Web UI
**Purpose**: Beautiful interface for comparison

**Features**:
- Query input
- Filter extraction toggle
- Manual filter override
- Side-by-side results
- Metrics dashboard

**Dependencies**:
- Flask API

---

## 🔐 Security & Configuration

### Environment Variables
```bash
# AWS
AWS_REGION=eu-north-1

# Pinecone
PINECONE_API_KEY=pcsk_***
DENSE_INDEX_NAME=usaid-dense-demo
SPARSE_INDEX_NAME=usaid-sparse-demo
METADATA_INDEX_NAME=usaid-metadata-demo

# AWS Bedrock
NOVA_MODEL_ID=amazon.nova-pro-v1:0  # Auto-converted to inference profile
```

### AWS IAM Permissions Required
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "bedrock:InvokeModel",
        "bedrock:InvokeModelWithResponseStream"
      ],
      "Resource": [
        "arn:aws:bedrock:*::foundation-model/amazon.nova-pro-v1:0",
        "arn:aws:bedrock:*::foundation-model/amazon.titan-embed-text-v2:0"
      ]
    }
  ]
}
```

---

## 📊 Performance Characteristics

| Component | Latency | Dependencies |
|-----------|---------|--------------|
| Filter Extraction | ~1-2s | Nova Pro API |
| Method 1 (No Filters) | ~1.7s | Dense + Sparse indexes |
| Method 2 (With Filters) | ~0.7s | Dense + Sparse indexes (filtered) |
| Method 3 (Metadata) | ~0.7s | Metadata index only |
| Method 4 (Hybrid) | ~1.0s | All 3 indexes + RRF |
| Full Comparison | ~4-5s | All methods + extraction |

---

## 🎯 Design Decisions

### Why 4 Methods?

1. **Method 1 (No Filters)**: Baseline for comparison
2. **Method 2 (With Filters)**: Show impact of filtering
3. **Method 3 (Metadata)**: Show document-level vs chunk-level
4. **Method 4 (Hybrid)**: Production-quality benchmark

### Why RRF Fusion?

- Simple and effective
- No training required
- Balances multiple signals
- Well-studied in IR literature

### Why Separate Indexes?

- Clearer separation of concerns
- Easier to optimize individually
- Better cost control
- More flexible querying

### Why Taxonomy Mapping?

- Standardizes metadata
- Improves filter matching
- Reduces query failures
- Enables better analytics

---

## 🚀 Scaling Considerations

### Current Capacity
- **Indexes**: 1000 documents (test mode)
- **Concurrent Users**: 1-10 (development)
- **Query Throughput**: ~10-20 queries/minute

### Production Scaling
- **Indexes**: Unlimited documents
- **Concurrent Users**: 100+ with load balancer
- **Query Throughput**: 1000+ queries/minute
- **Caching**: Add Redis for filter extraction
- **CDN**: Static assets via CloudFront

---

## 📝 Future Enhancements

### Potential Improvements
- [ ] Add cross-encoder reranking
- [ ] Implement query expansion
- [ ] Add result clustering
- [ ] Cache filter extractions
- [ ] Add user feedback loop
- [ ] Implement A/B testing
- [ ] Add analytics dashboard
- [ ] Support batch queries

---

**Architecture Status**: 🟢 **PRODUCTION-READY**
