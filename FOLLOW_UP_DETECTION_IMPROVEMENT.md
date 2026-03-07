# Follow-up Detection Improvement

## Issue
The query "explain movie recommendation" wasn't being recognized as a follow-up to "what is machine learning" because:
1. It doesn't contain explicit follow-up indicators like "it", "its", "tell me more"
2. Query expansion only triggered for DOCUMENT_SPECIFIC queries with specific indicators
3. GENERAL_KNOWLEDGE queries weren't being checked for follow-up context

## Fixes Applied

### 1. Enhanced Follow-up Detection for GENERAL_KNOWLEDGE
**Before**: General knowledge queries were never expanded, even if they were follow-ups.

**After**: 
- Check if GENERAL_KNOWLEDGE query is a follow-up
- Use LLM to determine if query refers to previous conversation
- Expand query to include context if it's a follow-up
- Example: "explain movie recommendation" → "explain movie recommendation systems in machine learning"

### 2. Improved Follow-up Indicators
**Before**: Only checked for explicit pronouns and phrases.

**After**: Added more indicators:
- 'explain', 'how does', 'what is', 'what are'
- Check for word overlap between query and conversation history
- Use LLM to intelligently detect follow-ups

### 3. Better Query Expansion for Document Queries
**Before**: Only expanded if query contained specific indicators.

**After**: 
- Check word overlap with conversation history
- Use intelligent detection, not just keyword matching
- Expand queries that mention topics from previous conversation

### 4. Enhanced Classification Prompt
**Before**: Classification didn't consider conversation history for follow-ups.

**After**: 
- Classification prompt now explicitly checks for follow-ups
- Considers if query mentions topics from conversation history
- Better detection of contextual questions

## How It Works Now

### Example Flow:
1. **User**: "what is machine learning"
2. **Assistant**: [Answer about ML, mentions movie recommendations]
3. **User**: "explain movie recommendation"
4. **System**: 
   - Detects this is GENERAL_KNOWLEDGE
   - Checks if it's a follow-up → YES (movie recommendation was mentioned)
   - Expands query: "explain movie recommendation systems in machine learning"
   - Uses expanded query for search and answer
   - Includes conversation history in prompt

## Technical Details

### Follow-up Detection Logic
```python
# For GENERAL_KNOWLEDGE queries
1. Check if history exists
2. Use LLM to determine if query is a follow-up
3. If follow-up, expand query with context
4. Use expanded query for search
5. Include history in final prompt

# For DOCUMENT_SPECIFIC queries
1. Check for explicit indicators (pronouns, etc.)
2. Check for word overlap with history
3. Check if query mentions topics from history
4. Expand query if follow-up detected
```

## Benefits

1. **Better Context Understanding** - System understands follow-ups even without explicit pronouns
2. **Smarter Expansion** - Uses LLM to intelligently expand queries
3. **Comprehensive Coverage** - Works for both GENERAL_KNOWLEDGE and DOCUMENT_SPECIFIC queries
4. **Natural Conversations** - Users can ask follow-ups naturally

## Status
✅ Fixes applied
✅ Backend restarted
✅ Ready for testing

## Test Cases

### Test 1: General Knowledge Follow-up
1. "what is machine learning"
2. "explain movie recommendation"
3. **Expected**: System understands it's about ML movie recommendations

### Test 2: Document Follow-up
1. "tell me about USAID programs in Kenya"
2. "what were the results"
3. **Expected**: System understands "results" refers to Kenya programs

### Test 3: Implicit Follow-up
1. "what is renewable energy"
2. "how does solar power work"
3. **Expected**: System understands solar power in context of renewable energy












