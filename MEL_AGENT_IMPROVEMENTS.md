# MEL Agent Generation Improvements

## Current Implementation Analysis

### Strengths
- ✅ Uses RAG to find similar programs
- ✅ Streams progress updates to frontend
- ✅ Includes source citations
- ✅ Follows industry standards (USAID, UN, World Bank)

### Current Limitations

1. **Single-Step Generation**: Entire plan generated in one LLM call
   - Risk of incomplete sections
   - Higher chance of JSON errors
   - No iterative refinement

2. **Basic Source Utilization**: 
   - Only uses first 3 chunks per source
   - Doesn't extract specific data points
   - Sources added to context but not intelligently used

3. **Simple Query Construction**:
   - Basic string concatenation
   - Single query attempt
   - No query optimization

4. **Long Monolithic Prompt**:
   - ~400 lines of prompt text
   - May hit context limits
   - Hard to maintain

5. **Basic JSON Handling**:
   - Simple regex extraction
   - No retry mechanism
   - No validation

## Recommended Improvements

### 1. Multi-Step Generation (HIGH PRIORITY)

**Problem**: Single-shot generation can produce incomplete or inconsistent plans.

**Solution**: Break generation into 5 steps:
1. **Structure & Theory of Change** - Foundation first
2. **Indicators** - Core metrics with extracted data
3. **Evaluation & Data Collection** - Methods and approaches
4. **Supporting Sections** - Budget, roles, risks
5. **Executive Summary & Validation** - Final polish

**Benefits**:
- Better quality per section
- Easier error recovery
- Can validate each step
- More reliable JSON generation

**Implementation**: See `mel_agent_improvements.py` → `generate_mel_plan_multi_step()`

---

### 2. Intelligent Source Data Extraction (HIGH PRIORITY)

**Problem**: Sources are included in context but specific data points aren't extracted.

**Solution**: Add a pre-processing step that extracts:
- Baselines and targets (with source IDs)
- Indicators (with relevance scores)
- Data collection methods
- Budget figures
- Evaluation approaches

**Benefits**:
- More accurate citations
- Better data utilization
- Can match extracted data to program context
- Reduces context window size

**Implementation**: See `mel_agent_improvements.py` → `extract_data_from_sources()`

---

### 3. Improved Query Generation (MEDIUM PRIORITY)

**Problem**: Basic query construction may miss relevant documents.

**Solution**: Use LLM to generate multiple optimized queries:
- Program-focused query
- MEL-focused query
- Sector/location query
- Objective-focused query

Then combine results from all queries.

**Benefits**:
- Better document retrieval
- More comprehensive source coverage
- Handles edge cases better

**Implementation**: See `mel_agent_improvements.py` → `build_improved_search_queries()`

---

### 4. Enhanced Prompt Engineering (MEDIUM PRIORITY)

**Current Issues**:
- Very long prompt (~400 lines)
- Repetitive instructions
- Hard to maintain

**Improvements**:
- Use few-shot examples for better quality
- Break into smaller, focused prompts
- Add chain-of-thought reasoning
- Include validation steps in prompts

**Example Few-Shot Structure**:
```
Example 1: Health Program MEL Plan
[Show example indicators, baselines, targets]

Example 2: Education Program MEL Plan
[Show example structure]

Now generate for: [User's program]
```

---

### 5. Better JSON Handling (HIGH PRIORITY)

**Current**: Basic regex extraction, no retry

**Improvements**:
1. **JSON Repair Function**: Use LLM to fix malformed JSON
2. **Section-by-Section Validation**: Validate each section as generated
3. **Retry Logic**: If JSON fails, retry with repair instructions
4. **Structured Output**: If model supports it, use structured output format

**Implementation**: See `mel_agent_improvements.py` → `repair_json()`

---

### 6. Context Window Optimization (MEDIUM PRIORITY)

**Problem**: Including 10 sources with 3 chunks each = large context

**Solution**:
- Prioritize chunks by relevance score
- Use summarization for less relevant sources
- Focus context on section being generated
- Implement chunk ranking

**Example**:
```python
# Instead of: all chunks from all sources
# Use: top 5 most relevant chunks per source, ranked by score
for source in sources:
    top_chunks = sorted(source['chunks'], key=lambda x: x['score'], reverse=True)[:5]
```

---

### 7. Source Relevance Scoring (LOW PRIORITY)

**Enhancement**: Score sources by:
- Sector match
- Location match
- Program type match
- Recency
- Quality indicators

Then prioritize higher-scoring sources in context.

---

### 8. Iterative Refinement (LOW PRIORITY)

**Enhancement**: After initial generation:
1. Validate completeness
2. Check for missing citations
3. Refine sections that need improvement
4. Add missing indicators

---

## Implementation Priority

### Phase 1 (Immediate - High Impact)
1. ✅ Multi-step generation
2. ✅ Source data extraction
3. ✅ JSON repair function

### Phase 2 (Short-term - Medium Impact)
4. Improved query generation
5. Enhanced prompt engineering
6. Context window optimization

### Phase 3 (Long-term - Nice to Have)
7. Source relevance scoring
8. Iterative refinement
9. Advanced validation

---

## Code Integration

To integrate these improvements into `mel_agent_api.py`:

1. **Import the new functions**:
```python
from mel_agent_improvements import (
    extract_data_from_sources,
    build_improved_search_queries,
    generate_mel_plan_multi_step,
    repair_json
)
```

2. **Update the streaming endpoint**:
```python
# In generate_mel_plan_stream():
# Step 1: Generate better queries
queries = build_improved_search_queries(program_info, call_nova_pro)

# Step 2: Search with multiple queries
all_chunks = []
for query in queries:
    results = retrieval_system.method5_hybrid_current(query=query, ...)
    all_chunks.extend(results.get('results', []))

# Step 3: Extract data from sources
extracted_data = extract_data_from_sources(sources, program_info, call_nova_pro)

# Step 4: Generate using multi-step approach
mel_plan = generate_mel_plan_multi_step(
    program_info, sources, extracted_data, 
    call_nova_pro, yield_status_fn
)
```

---

## Expected Improvements

### Quality
- **More accurate citations**: Extracted data points with source IDs
- **Better indicators**: Using real data from similar programs
- **More complete plans**: Multi-step ensures all sections generated
- **Fewer JSON errors**: Better parsing and repair

### Performance
- **Better source matching**: Multiple optimized queries
- **Smaller context windows**: Extracted data vs full chunks
- **Faster recovery**: Section-by-section error handling

### User Experience
- **More detailed progress**: 5 steps vs 3-4 status messages
- **Better source utilization**: More relevant data extracted
- **Higher success rate**: Better error handling

---

## Testing Recommendations

1. **Test with various program types**: Health, Education, Agriculture, etc.
2. **Test with sparse inputs**: Minimal program info
3. **Test with rich inputs**: Detailed program descriptions
4. **Test error cases**: Malformed JSON, missing sources, etc.
5. **Compare outputs**: Old vs new generation method

---

## Metrics to Track

- **Generation success rate**: % of successful generations
- **JSON error rate**: % of JSON parsing failures
- **Source citation rate**: % of indicators with citations
- **Generation time**: Average time per plan
- **User satisfaction**: Quality ratings

---

## Notes

- The improvements are backward compatible
- Can be enabled via feature flag
- Old method can remain as fallback
- Gradual rollout recommended



