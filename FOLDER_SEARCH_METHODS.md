# Folder Search Feature - Two Methods Explained

The Folder Search feature uses **two different search methods** depending on the `use_direct_search` toggle:

---

## Method 1: Pinecone RAG Mode (Default)
**When:** `use_direct_search = false` (default)

### How It Works:

1. **Get All Documents from S3**
   - Lists all files in the specified folder from S3 bucket
   - Creates a list of all document `s3_key` paths

2. **Generate Query Embedding**
   - Converts user query to embedding vector using Amazon Titan Embed v2
   - Creates a 1024-dimensional vector representation

3. **Search Pinecone Indexes**
   - Queries **both** sparse (BM25) and dense (semantic) indexes
   - Searches with `top_k = min(5000, folder_size * 3)` to find all matches
   - Optionally filters by folder prefix using `s3_key` metadata
   - Gets similarity scores for each matching document

4. **Extract Documents WITH Information**
   - Combines results from both indexes
   - Filters to only include documents in the target folder
   - Creates a set of `s3_key`s that contain the query information

5. **Find Documents WITHOUT Information**
   - Compares folder documents against documents with info
   - Returns documents that are in the folder but NOT in search results
   - These are the documents missing the information

### Advantages:
- ✅ **Fast** - Single query to Pinecone indexes
- ✅ **Cost-effective** - No LLM calls needed
- ✅ **Uses pre-computed embeddings** - Leverages existing RAG infrastructure
- ✅ **Scalable** - Can handle large folders efficiently

### Limitations:
- ⚠️ **May miss documents** - Only returns top-K results (up to 5000)
- ⚠️ **Requires Pinecone indexes** - Won't work if indexes are unavailable
- ⚠️ **Depends on embedding quality** - Accuracy depends on how well documents were indexed

### Use Case:
Best for **quick searches** when you want to find documents missing information using the existing RAG infrastructure.

---

## Method 2: Direct Search Mode
**When:** `use_direct_search = true`

This method has **two sub-modes** that are automatically selected:

### Sub-Mode 2A: Embedding-Based Direct Search (Preferred)
**When:** Pinecone indexes are available

#### How It Works:

1. **Get All Documents from S3**
   - Lists all files in the specified folder

2. **Generate Query Embedding Once**
   - Creates embedding for user query (Amazon Titan Embed v2)

3. **Check Each Document Individually**
   - For each document in the folder:
     - Queries Pinecone with the query embedding
     - Filters by exact `s3_key` match: `{'s3_key': {'$eq': document.s3_key}}`
     - Gets similarity score from both sparse and dense indexes
     - Uses best score from either index
   - Compares score against threshold (default: 0.5)
   - If score ≥ threshold → document contains info
   - If score < threshold → document doesn't contain info

4. **Process in Parallel**
   - Uses up to 10 parallel workers
   - Streams progress updates to frontend

#### Advantages:
- ✅ **Checks ALL documents** - No top-K limitation
- ✅ **Fast** - Embedding queries are quick
- ✅ **Cost-effective** - No LLM calls
- ✅ **More accurate** - Individual document checks vs. global search

#### Limitations:
- ⚠️ **Requires Pinecone indexes** - Falls back to LLM if unavailable
- ⚠️ **Threshold tuning** - Similarity threshold may need adjustment

---

### Sub-Mode 2B: LLM-Based Direct Search (Fallback)
**When:** Pinecone indexes are NOT available

#### How It Works:

1. **Get All Documents from S3**
   - Lists all files in the folder

2. **Process Each Document**
   - For each document:
     - Extracts text from file (PDF, DOCX, TXT, MD)
     - Calls **Nova 2 Lite LLM** with prompt:
       ```
       "Does the following document contain information about: [query]?
       
       Document: [extracted text]
       
       Answer only YES or NO."
     ```
   - LLM analyzes document content semantically
   - Returns YES/NO based on LLM response

3. **Process in Parallel**
   - Uses up to 5 parallel workers (fewer to avoid rate limits)
   - Streams progress updates to frontend

#### Advantages:
- ✅ **Checks ALL documents** - No limitations
- ✅ **Very accurate** - LLM understands context and meaning
- ✅ **Works without Pinecone** - Can function independently
- ✅ **Semantic understanding** - Better than keyword matching

#### Limitations:
- ⚠️ **Slower** - LLM call per document
- ⚠️ **More expensive** - Cost per LLM API call
- ⚠️ **Rate limits** - Fewer parallel workers needed

---

## Comparison Table

| Feature | Pinecone RAG Mode | Direct Search (Embeddings) | Direct Search (LLM) |
|---------|-------------------|---------------------------|---------------------|
| **Speed** | ⚡⚡⚡ Very Fast | ⚡⚡ Fast | ⚡ Slower |
| **Cost** | 💰 Low | 💰 Low | 💰💰 Higher |
| **Accuracy** | 🎯 Medium | 🎯 Medium-High | 🎯 Very High |
| **Coverage** | ⚠️ Top-K only | ✅ All documents | ✅ All documents |
| **Requires Pinecone** | ✅ Yes | ✅ Yes | ❌ No |
| **Parallel Workers** | N/A (single query) | 10 workers | 5 workers |
| **Progress Updates** | ❌ No | ✅ Yes (streaming) | ✅ Yes (streaming) |

---

## When to Use Which Method?

### Use **Pinecone RAG Mode** when:
- You want the fastest results
- You're okay with potentially missing some documents (top-K limitation)
- Pinecone indexes are available and well-maintained
- Cost is a primary concern

### Use **Direct Search (Embeddings)** when:
- You need to check ALL documents (no misses)
- Pinecone indexes are available
- You want a good balance of speed and accuracy
- You want progress updates

### Use **Direct Search (LLM)** when:
- Pinecone indexes are unavailable
- You need maximum accuracy
- You're willing to wait longer for results
- Documents need deep semantic understanding

---

## Technical Details

### Similarity Threshold (Embedding-Based)
- **Default:** 0.5
- **Meaning:** Documents with similarity score ≥ 0.5 are considered to contain the information
- **Adjustable:** Can be modified in code (line 354 in `proposal_navigator_api.py`)

### Query Embedding Model
- **Model:** `amazon.titan-embed-text-v2:0`
- **Dimensions:** 1024
- **Normalized:** Yes

### LLM Model (Direct Search)
- **Model:** `eu.amazon.nova-2-lite-v1:0` (with fallback to `amazon.nova-2-lite-v1:0`)
- **Reason:** Fast, cost-effective, good for classification tasks

### File Format Support
- **PDF:** PyPDF2
- **DOCX:** python-docx
- **TXT/MD:** Direct text reading

---

## Summary

The Folder Search feature provides **flexible search capabilities** with three approaches:
1. **Fast RAG search** (Pinecone top-K)
2. **Comprehensive embedding search** (checks all documents)
3. **Accurate LLM search** (deep semantic analysis)

The system automatically selects the best available method based on configuration and availability of resources.





















