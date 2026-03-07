# General Knowledge Query Analysis & Fix

## Issue Analysis

### Problem
The system was over-emphasizing USAID context for general knowledge questions like:
- "what is machine learning"
- "explain in detail real world application" (of ML)
- "preprocessing" (data preprocessing)

### Root Cause
1. **Low Relevance Threshold**: When documents were found (even with low relevance scores), the system was using them
2. **Forced Context Usage**: The prompt instructed the LLM to "use the context below" even when documents weren't highly relevant
3. **USAID Knowledge Base**: The knowledge base contains USAID documents, so even general queries might retrieve some documents
4. **No Relevance Check**: For GENERAL_KNOWLEDGE queries, there was no check to see if documents were actually relevant

### Example Flow (Before Fix)
1. User: "what is machine learning"
2. System finds some USAID documents that mention ML (low relevance, e.g., 0.3)
3. System uses those documents in prompt
4. LLM over-emphasizes USAID context in answer
5. Answer becomes: "Machine learning in the context of USAID's programs..."

## Fixes Applied

### 1. Relevance Threshold for GENERAL_KNOWLEDGE
**Before**: Used any documents found, regardless of relevance score

**After**: 
- Check if top document score > 0.45 (higher threshold than normal 0.35)
- If score is too low, treat as if no documents found
- Answer from general knowledge instead

### 2. Improved Prompt Instructions
**Before**: "Answer this question naturally and conversationally using the context below"

**After**: 
- Explicitly states: "This is a GENERAL KNOWLEDGE question"
- Instructs: "Answer primarily from general knowledge"
- Warns: "DO NOT force USAID or organization-specific context if the question is about general concepts"
- Changes "Context from Documents" to "Optional Context from Documents (use only if highly relevant)"

### 3. Better Context Handling
**Before**: Always used document context when chunks found

**After**:
- Only uses document context if relevance score > 0.45
- Falls back to general knowledge path if documents aren't relevant
- Maintains conversation history for follow-ups

## Code Changes

### Before
```python
if chunks:
    # Always use chunks, even if low relevance
    context = "\n\n".join([f"{chunk.get('text', '')[:500]}" for chunk in chunks[:10]])
    final_prompt = f"""Answer this question naturally and conversationally using the context below.
    
Context from Documents:
{context}
...
"""
```

### After
```python
# Check relevance for GENERAL_KNOWLEDGE queries
use_document_context = False
if chunks:
    top_score = chunks[0].get('score', 0) if chunks else 0
    # Only use documents if highly relevant (threshold: 0.45)
    if top_score > 0.45:
        use_document_context = True

if chunks and use_document_context:
    context = "\n\n".join([f"{chunk.get('text', '')[:500]}" for chunk in chunks[:10]])
    final_prompt = f"""This is a GENERAL KNOWLEDGE question. Answer primarily from general knowledge.
    
Optional Context from Documents (use only if highly relevant):
{context}
...
"""
else:
    # Answer from general knowledge (no document context)
    final_prompt = f"""{history_section}Current Question: {query_to_use}
    
Provide a COMPREHENSIVE, DETAILED, and WELL-STRUCTURED explanation from general knowledge...
"""
```

## Expected Behavior Now

### Test Case 1: General Knowledge Query
**Query**: "what is machine learning"

**Expected**:
- If documents found with score > 0.45: Use them but emphasize general knowledge
- If documents found with score ≤ 0.45: Ignore documents, answer from general knowledge
- Answer should be about ML in general, not USAID-specific

### Test Case 2: Follow-up Query
**Query**: "explain in detail real world application" (after "what is machine learning")

**Expected**:
- Understands it's about ML applications
- Answers about ML applications in general (healthcare, finance, etc.)
- NOT forced to be about USAID applications
- Maintains conversation context

### Test Case 3: Specific Concept
**Query**: "preprocessing" (after discussing ML)

**Expected**:
- Understands it's about data preprocessing for ML
- Answers about data preprocessing in general
- NOT forced to be about USAID data preprocessing
- Maintains conversation context

## Benefits

1. **Better General Knowledge Answers**: Answers focus on general concepts, not organization-specific context
2. **Relevance-Based**: Only uses documents when they're actually relevant
3. **Maintains Context**: Still handles follow-ups correctly
4. **Flexible**: Can still use documents if they're highly relevant (score > 0.45)

## Status
✅ Relevance threshold added (0.45 for GENERAL_KNOWLEDGE)
✅ Improved prompt instructions
✅ Better context handling
✅ Backend restarted
✅ Ready for testing

## Next Steps
Test with:
1. "what is machine learning" - should get general ML explanation
2. "explain in detail real world application" - should get general ML applications
3. "preprocessing" - should get general data preprocessing explanation

All should maintain conversation context but NOT force USAID context.












