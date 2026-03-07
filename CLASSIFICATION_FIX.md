# Classification Fix for Follow-up Queries

## Issue
When asking "tell me more about it" after "what is machine learning", the system was:
1. Classifying it as DOCUMENT_SPECIFIC (because it contains pronoun "it")
2. Bypassing the GENERAL_KNOWLEDGE path entirely
3. Using USAID documents with low relevance scores
4. Showing sources even though they're not relevant

## Root Cause
The classification prompt had this rule:
- "Questions with pronouns (it, its, they, them, this, that) or references = DOCUMENT_SPECIFIC"

This meant ALL follow-up questions with pronouns were automatically classified as DOCUMENT_SPECIFIC, even if the previous conversation was about general knowledge topics.

## Fix Applied

### Before
```python
classification_prompt = f"""...
- Questions with pronouns (it, its, they, them, this, that) or references = DOCUMENT_SPECIFIC
- If there is conversation history and the query seems to be a follow-up..., consider it a follow-up and classify as DOCUMENT_SPECIFIC or GENERAL_KNOWLEDGE based on whether it needs documents
...
"""
```

### After
```python
classification_prompt = f"""...
- **CRITICAL**: If there is conversation history and the query is a follow-up with pronouns (it, its, they, them, this, that) or phrases like "tell me more", "explain more":
  - Check the conversation history to see if the previous conversation was about GENERAL_KNOWLEDGE topics (like "what is machine learning", "explain data preprocessing", etc.)
  - If the previous conversation was about general knowledge/conceptual topics, classify as GENERAL_KNOWLEDGE
  - If the previous conversation was about specific USAID programs/projects/reports, classify as DOCUMENT_SPECIFIC
...
"""
```

## Key Changes

1. **Removed Automatic DOCUMENT_SPECIFIC Rule**: No longer automatically classifying all pronoun queries as DOCUMENT_SPECIFIC
2. **Context-Aware Classification**: Now checks conversation history to determine if follow-up is about general knowledge or documents
3. **Explicit Instructions**: Clear instructions to check previous conversation context before classifying

## Expected Behavior Now

### Test Case 1: General Knowledge Follow-up
**Conversation**:
1. "what is machine learning" → GENERAL_KNOWLEDGE
2. "tell me more about it" → Should be GENERAL_KNOWLEDGE (not DOCUMENT_SPECIFIC)

**Expected**:
- Classification checks history, sees previous query was about ML (general knowledge)
- Classifies as GENERAL_KNOWLEDGE
- Goes through GENERAL_KNOWLEDGE path with 0.45 threshold
- If documents found with low scores (< 0.45), answers from general knowledge
- No sources shown

### Test Case 2: Document-Specific Follow-up
**Conversation**:
1. "tell me about USAID programs in Kenya" → DOCUMENT_SPECIFIC
2. "what are its achievements" → Should be DOCUMENT_SPECIFIC

**Expected**:
- Classification checks history, sees previous query was about USAID programs (document-specific)
- Classifies as DOCUMENT_SPECIFIC
- Goes through DOCUMENT_SPECIFIC path
- Uses documents normally

### Test Case 3: Mixed Context
**Conversation**:
1. "what is machine learning" → GENERAL_KNOWLEDGE
2. "explain data preprocessing" → Should be GENERAL_KNOWLEDGE (about ML preprocessing)
3. "tell me more about it" → Should be GENERAL_KNOWLEDGE (about data preprocessing/ML)

**Expected**:
- All queries maintain GENERAL_KNOWLEDGE classification
- All go through GENERAL_KNOWLEDGE path with 0.45 threshold
- No irrelevant USAID sources shown

## Benefits

1. **Context-Aware**: Classification now considers conversation history
2. **Correct Routing**: Follow-up queries go to the right path (GENERAL_KNOWLEDGE vs DOCUMENT_SPECIFIC)
3. **Better Threshold Enforcement**: GENERAL_KNOWLEDGE queries get the 0.45 threshold check
4. **No Irrelevant Sources**: General knowledge follow-ups won't show USAID sources

## Status
✅ Improved classification prompt
✅ Context-aware follow-up detection
✅ Removed automatic DOCUMENT_SPECIFIC rule for pronouns
✅ Backend restarted
✅ Ready for testing

## Testing

Test with:
1. "what is machine learning" → Should be GENERAL_KNOWLEDGE
2. "tell me more about it" → Should be GENERAL_KNOWLEDGE (checks history, sees ML topic)
3. "how does it work in practice" → Should be GENERAL_KNOWLEDGE (checks history, sees ML topic)

All should:
- Be classified as GENERAL_KNOWLEDGE
- Go through GENERAL_KNOWLEDGE path
- Use 0.45 threshold
- Not show irrelevant USAID sources












