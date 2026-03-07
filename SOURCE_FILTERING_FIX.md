# Source Filtering Fix for GENERAL_KNOWLEDGE Queries

## Issue
When asking general knowledge questions like "what is machine learning" or "tell me more about it", the system was:
1. Finding USAID documents with low relevance scores (0.253, 0.234, etc.)
2. NOT using document context (correctly - because scores < 0.45 threshold)
3. BUT still showing sources in the response (incorrectly)

This caused confusion because:
- The system correctly answered from general knowledge
- But showed USAID document sources that weren't actually used
- Users might think the answer came from those documents

## Root Cause
The code was checking if `top_score > 0.45` to decide whether to use document context, but:
1. Even when `use_document_context = False`, sources were still being prepared from chunks
2. Then sources were shown if `sources[0]['score'] > 0.35` (different threshold!)
3. So even if we didn't use document context (score <= 0.45), we might still show sources (if score > 0.35)

## Fix Applied

### Before
```python
# Check relevance
if top_score > 0.45:
    use_document_context = True

if chunks and use_document_context:
    # Use document context
    ...
else:
    # Answer from general knowledge
    ...

# ALWAYS prepare sources, even if we didn't use document context
unique_sources = {}
for chunk in chunks[:15] if chunks else []:
    ...

# Show sources if score > 0.35 (different threshold!)
if sources and sources[0]['score'] > 0.35:
    filtered_sources = [s for s in sources if s['score'] > 0.3]
```

### After
```python
# Check relevance
if top_score > 0.45:
    use_document_context = True

if chunks and use_document_context:
    # Use document context
    ...
    # ONLY prepare sources if we used document context
    unique_sources = {}
    for chunk in chunks[:15]:
        ...
    sources = sorted(unique_sources.values(), ...)
    filtered_sources = ...
else:
    # Answer from general knowledge
    ...
    # NO sources - we didn't use document context
    filtered_sources = []
```

## Key Changes

1. **Conditional Source Preparation**: Sources are only prepared if `use_document_context = True`
2. **No Sources for General Knowledge**: When answering from general knowledge (no document context), `filtered_sources = []`
3. **Consistent Threshold**: Uses the same 0.45 threshold for both using context and showing sources

## Expected Behavior Now

### Test Case 1: Low Relevance Documents
**Query**: "what is machine learning"
**Documents Found**: USAID documents with scores 0.253, 0.234, etc.
**Expected**:
- `top_score = 0.253 < 0.45` → `use_document_context = False`
- Answer from general knowledge (no USAID context)
- `filtered_sources = []` (no sources shown)

### Test Case 2: High Relevance Documents
**Query**: "what is machine learning" (if somehow highly relevant USAID docs found)
**Documents Found**: USAID documents with scores 0.50, 0.48, etc.
**Expected**:
- `top_score = 0.50 > 0.45` → `use_document_context = True`
- Answer uses document context
- Sources shown (if cited or score > 0.35)

### Test Case 3: Follow-up Query
**Query**: "tell me more about it" (after "what is machine learning")
**Documents Found**: USAID documents with scores 0.253, 0.234, etc.
**Expected**:
- `top_score = 0.253 < 0.45` → `use_document_context = False`
- Answer from general knowledge about ML (maintaining conversation context)
- `filtered_sources = []` (no sources shown)

## Benefits

1. **Clearer Responses**: No confusing sources when answering from general knowledge
2. **Consistent Behavior**: Same threshold for using context and showing sources
3. **Better UX**: Users won't see irrelevant USAID sources for general knowledge questions
4. **Accurate Citations**: Sources only shown when actually used

## Status
✅ Conditional source preparation implemented
✅ No sources shown when document context not used
✅ Consistent threshold (0.45) for both decisions
✅ Backend restarted
✅ Ready for testing

## Testing

Test with:
1. "what is machine learning" → Should have no sources (if USAID docs found with low scores)
2. "tell me more about it" → Should have no sources (if USAID docs found with low scores)
3. "how does it work in practice" → Should have no sources (if USAID docs found with low scores)

All should maintain conversation context but NOT show irrelevant USAID sources.












