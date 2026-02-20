# Contextual Retrieval Implementation

## Overview

This implementation follows **Anthropic's Contextual Retrieval approach** as described in their engineering blog post: https://www.anthropic.com/engineering/contextual-retrieval

Contextual Retrieval enhances traditional RAG systems by adding contextual information to each chunk before embedding, significantly improving retrieval accuracy.

---

## What is Contextual Retrieval?

### The Problem with Traditional RAG

Traditional RAG systems chunk documents and embed each chunk independently. This loses important context:
- **Where** is this chunk in the document?
- **What** is the broader topic being discussed?
- **How** does this chunk relate to the document's main purpose?

### The Contextual Retrieval Solution

Before embedding each chunk, we:
1. **Generate contextual information** using an LLM that explains the chunk's position and purpose within the document
2. **Prepend this context** to the chunk before embedding
3. **Store both versions**: the original chunk (for display) and the contextual information (for reference)

---

## Implementation Details

### Architecture

```
Document → Chunks → For each chunk:
                    ├─ Generate Context (via Groq LLM)
                    ├─ Prepend Context to Chunk
                    ├─ Generate Embedding (via Titan)
                    └─ Store in Pinecone with metadata
```

### Code Flow

1. **Document Loading** ([simple_index_creator.py:531-534](simple_index_creator.py#L531-L534))
   ```python
   content = download_s3_document(doc['key'])
   doc_metadata = load_metadata_from_s3(doc['key'])
   chunks = chunk_text(content)
   ```

2. **Context Generation** ([simple_index_creator.py:238-316](simple_index_creator.py#L238-L316))
   ```python
   chunk_context = generate_chunk_context(
       chunk=chunk,
       full_document=content,
       metadata=doc_metadata,
       chunk_index=i,
       total_chunks=len(chunks)
   )
   ```

3. **Embedding Generation** ([simple_index_creator.py:557-568](simple_index_creator.py#L557-L568))
   ```python
   if chunk_context:
       chunk_for_embedding = f"{chunk_context}\n\n{chunk}"
   else:
       chunk_for_embedding = chunk  # Fallback

   embedding = get_titan_embedding(chunk_for_embedding)
   ```

4. **Metadata Storage** ([simple_index_creator.py:579-592](simple_index_creator.py#L579-L592))
   ```python
   chunk_metadata = {
       'chunk_text': chunk[:1000],          # Original chunk
       'chunk_context': chunk_context[:500], # Generated context
       'has_context': True,
       # ... other metadata
   }
   ```

---

## Configuration

### Environment Variables

Add to your `.env` file:

```bash
# Enable/disable contextual retrieval
CONTEXTUAL_RETRIEVAL_ENABLED=true

# Groq API credentials (for context generation)
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=llama-3.3-70b-versatile
```

### Toggle Contextual Retrieval

Set `CONTEXTUAL_RETRIEVAL_ENABLED=false` to use basic context headers instead of LLM-generated context.

---

## How It Works: Example

### Input Chunk
```
The program trained 500 smallholder farmers in modern irrigation
techniques, resulting in a 40% increase in crop yields. Participants
received drip irrigation equipment and attended 12 weekly workshops
on water management.
```

### Document Context
- **Title**: "Kenya Agriculture Modernization Project Evaluation"
- **Region**: Sub-Saharan Africa
- **Country**: Kenya
- **Sectors**: Agriculture & Food Security

### Generated Context (via Groq LLM)
```
This chunk discusses the training outcomes and methodology of the
Kenya Agriculture Modernization Project, specifically detailing the
farmer training program's impact on crop yields through irrigation
improvements.
```

### Final Embedded Text
```
This chunk discusses the training outcomes and methodology of the
Kenya Agriculture Modernization Project, specifically detailing the
farmer training program's impact on crop yields through irrigation
improvements.

The program trained 500 smallholder farmers in modern irrigation
techniques, resulting in a 40% increase in crop yields. Participants
received drip irrigation equipment and attended 12 weekly workshops
on water management.
```

### Benefits
- **Better semantic matching**: Queries about "agricultural training outcomes" will better match this chunk
- **Disambiguation**: The context distinguishes this from chunks about program costs or implementation challenges
- **Richer embeddings**: The embedding captures both the specific details AND the broader context

---

## Prompt Engineering

The context generation prompt ([simple_index_creator.py:269-292](simple_index_creator.py#L269-L292)) includes:

1. **Full document context** (first 5000 chars)
2. **Document metadata** (title, region, country, sectors, beneficiaries)
3. **Chunk position** (e.g., "chunk 5/20")
4. **Clear instructions**:
   - Explain what this chunk discusses
   - Relate it to the document's main topic
   - Help distinguish it from other parts

### Prompt Template
```xml
<document>
{document_context}
</document>

Document Metadata:
- Title: {title}
- Region: {region}
- Country: {country}
- Sectors: {sectors}
- Target Beneficiaries: {beneficiaries}

This document has been divided into {total_chunks} chunks.
You are analyzing chunk {chunk_index + 1}/{total_chunks}.

<chunk>
{chunk[:500]}
</chunk>

Please provide a concise context (2-3 sentences, max 100 words)
that situates this chunk within the whole document.
The context should:
1. Explain what this chunk discusses
2. Relate it to the document's main topic/purpose
3. Help distinguish it from other parts of the document

Provide ONLY the contextual summary, no additional commentary.
```

---

## Performance Metrics

### Expected Improvements

Based on Anthropic's research, contextual retrieval can improve:
- **Retrieval accuracy**: Up to 67% reduction in retrieval failures
- **Top-k precision**: Better ranking of relevant chunks
- **Semantic understanding**: Richer embeddings with more context

### Cost Analysis

**Per Document** (assuming 60 chunks):
- **LLM calls**: 60 × context generation (~150 tokens each)
  - Cost: ~$0.0015 per document (using Groq)
- **Embeddings**: 60 × Titan v2 embeddings
  - Cost: ~$0.006 per document

**Total additional cost**: ~$0.0075 per document
**Processing time increase**: ~2-3x (due to LLM calls)

### Performance Tuning

1. **Reduce LLM calls**: Cache contexts for similar chunks
2. **Batch processing**: Generate contexts in parallel
3. **Optimize prompt**: Reduce token usage while maintaining quality
4. **Selective contextual retrieval**: Only generate context for chunks > 200 words

---

## Testing

### Run with Contextual Retrieval

```bash
# Enable in .env
CONTEXTUAL_RETRIEVAL_ENABLED=true

# Run indexing
python simple_index_creator.py
```

### Expected Output

```
=== Processing Dense Index (Chunk-Level Semantic) ===
🎯 Contextual Retrieval: ENABLED (using Anthropic's approach)
================================================================================

Processing chunks: 100%|████████████| 15/15 [02:30<00:00,  10.0s/doc]

✓ Dense index populated: 892 chunks
✓ Contextual chunks: 892/892 (100.0%)
```

### Disable Contextual Retrieval

```bash
# Disable in .env
CONTEXTUAL_RETRIEVAL_ENABLED=false

# Run indexing
python simple_index_creator.py
```

### Compare Results

Use the test suite to compare retrieval quality:

```bash
# Test with contextual retrieval
python test_end_to_end.py --full > results_with_context.txt

# Disable and test again
# (set CONTEXTUAL_RETRIEVAL_ENABLED=false, rebuild indexes)
python test_end_to_end.py --full > results_without_context.txt

# Compare
diff results_with_context.txt results_without_context.txt
```

---

## Metadata Structure

### Chunk Metadata (with Contextual Retrieval)

```json
{
  "id": "docs_PA-00D-5Q7.txt_chunk_0",
  "values": [1024-dim embedding],
  "metadata": {
    "s3_key": "docs/PA-00D-5Q7.txt",

    "chunk_text": "The original chunk text...",
    "chunk_context": "This chunk discusses the project's impact...",
    "has_context": true,

    "chunk_index": 0,
    "total_chunks": 15,

    "title": "Kenya Agriculture Project",
    "region": "Sub-Saharan Africa",
    "country": ["Kenya"],
    "sectors": ["Agriculture & Food Security"],
    "fiscal_year": ["FY2024"]
  }
}
```

### Fields

- `chunk_text`: Original chunk (max 1000 chars) - used for display in results
- `chunk_context`: LLM-generated context (max 500 chars) - used for debugging/review
- `has_context`: Boolean flag indicating if contextual retrieval was used
- Other fields: Same as before (filtering metadata)

---

## Troubleshooting

### Issue: Context generation failing

**Symptoms**: `has_context: false` for many chunks

**Possible causes**:
1. Groq API key not set or invalid
2. Rate limiting from Groq API
3. Document context too large (>5000 chars triggering errors)

**Solutions**:
```bash
# Check API key
echo $GROQ_API_KEY

# Test Groq connection
python -c "from groq import Groq; client = Groq(); print('OK')"

# Review error logs
python simple_index_creator.py 2>&1 | grep "Error generating context"
```

### Issue: Slow processing

**Symptoms**: 10-20 seconds per chunk

**Solutions**:
1. **Reduce document context**: Change `content[:5000]` to `content[:2000]`
2. **Use faster model**: Change to `llama-3.1-8b-instant` (faster, slightly lower quality)
3. **Batch process**: Implement parallel context generation
4. **Disable for testing**: Set `CONTEXTUAL_RETRIEVAL_ENABLED=false`

### Issue: High API costs

**Solutions**:
1. **Test with small batch**: Use `--max-files 5` first
2. **Optimize prompt**: Reduce context size and instructions
3. **Selective retrieval**: Only generate context for important chunks
4. **Cache contexts**: Store generated contexts and reuse

---

## Advanced: BM25 Contextual Retrieval

As an alternative or complement to LLM-based contextual retrieval, you can use BM25 to extract relevant context:

```python
from rank_bm25 import BM25Okapi

def generate_bm25_context(chunk, full_document, top_k=3):
    """Extract relevant sentences from document using BM25"""
    sentences = full_document.split('.')
    tokenized_sentences = [s.split() for s in sentences]
    tokenized_chunk = chunk.split()

    bm25 = BM25Okapi(tokenized_sentences)
    scores = bm25.get_scores(tokenized_chunk)

    top_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]
    context_sentences = [sentences[i] for i in top_indices]

    return '. '.join(context_sentences)
```

**Pros**:
- No API costs
- Very fast
- Deterministic

**Cons**:
- Less semantic understanding
- May extract less relevant context
- Requires more tuning

---

## Best Practices

### 1. Start Small
Test with 5-10 documents first to validate the approach before processing your entire corpus.

### 2. Monitor Quality
Regularly review generated contexts to ensure they're helpful:
```python
# Sample some contexts
from pinecone import Pinecone
pc = Pinecone(api_key="...")
index = pc.Index("usaid-dense-demo")

results = index.query(
    vector=[0]*1024,
    top_k=10,
    include_metadata=True,
    namespace="usaid"
)

for match in results['matches']:
    print(f"Chunk: {match['metadata']['chunk_text'][:100]}")
    print(f"Context: {match['metadata'].get('chunk_context', 'N/A')}")
    print("-" * 80)
```

### 3. A/B Test
Compare retrieval quality with and without contextual retrieval using your actual queries.

### 4. Tune Prompt
Experiment with different prompt templates to optimize context quality for your domain.

### 5. Cost Control
Monitor Groq API usage and set up alerts if costs exceed expectations.

---

## References

1. **Anthropic Blog Post**: [Contextual Retrieval](https://www.anthropic.com/engineering/contextual-retrieval)
2. **Groq API Docs**: https://console.groq.com/docs
3. **Amazon Titan Embeddings**: https://docs.aws.amazon.com/bedrock/latest/userguide/titan-embedding-models.html
4. **Pinecone Metadata**: https://docs.pinecone.io/docs/metadata-filtering

---

## Summary

✅ **Implemented**: LLM-based contextual retrieval using Groq
✅ **Configurable**: Enable/disable via environment variable
✅ **Metadata**: Stores both original chunk and context
✅ **Tested**: Compatible with existing retrieval pipeline
✅ **Documented**: Complete implementation guide

**Next steps**:
1. Test with your documents
2. Compare retrieval quality
3. Optimize costs and performance
4. Deploy to production

---

Built following Anthropic's Contextual Retrieval approach 🎯
