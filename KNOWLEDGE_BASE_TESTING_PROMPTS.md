# Knowledge Base Testing Prompts (Document-Specific Queries)

## Test Suite: Natural Conversational Prompts for USAID Knowledge Base

Use these prompts in sequence to test if conversation context is being maintained when using the USAID knowledge base.

---

## Test 1: Basic Follow-up with Pronoun

**Purpose**: Test if the system understands pronouns refer to previous USAID topics.

```
1. tell me about USAID programs in Kenya

2. what are their achievements

3. how effective are they
```

**Expected**: 
- Query 2 should understand "their" = USAID programs in Kenya
- Query 3 should understand "they" = USAID programs in Kenya

---

## Test 2: Follow-up Without Explicit Reference

**Purpose**: Test if the system understands implicit follow-ups about USAID topics.

```
1. tell me about USAID health programs

2. what about education programs

3. and agriculture programs?
```

**Expected**:
- Query 2 should understand it's about USAID education programs
- Query 3 should understand it's about USAID agriculture programs

---

## Test 3: Topic Progression

**Purpose**: Test if the system maintains context through topic progression.

```
1. tell me about USAID programs in Kenya

2. what are the health initiatives

3. what about education

4. how do they compare
```

**Expected**:
- Query 2 should understand it's about health initiatives in Kenya
- Query 3 should understand it's about education in Kenya
- Query 4 should understand "they" = health and education initiatives in Kenya

---

## Test 4: Detailed Follow-up

**Purpose**: Test if the system understands "explain in detail" refers to main topic.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives in detail

3. what are the key outcomes
```

**Expected**:
- Query 3 should understand "key outcomes" = outcomes of health initiatives in Kenya (not all programs)

---

## Test 5: Multiple References

**Purpose**: Test if the system handles multiple references in one query.

```
1. tell me about USAID health and education programs in Kenya

2. how do they differ

3. which one is more successful
```

**Expected**:
- Query 2 should understand "they" = health and education programs
- Query 3 should understand "which one" = health vs education programs

---

## Test 6: Context Switching

**Purpose**: Test if the system maintains context when switching subtopics.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives

3. what are the key components

4. what about education programs

5. what are their key components
```

**Expected**:
- Query 3 should understand "key components" = health initiatives components
- Query 5 should understand "their" = education programs components (not health)

---

## Test 7: Long Conversation

**Purpose**: Test if context is maintained in longer conversations (should use summary).

```
1. tell me about USAID programs in Kenya

2. what are the health initiatives

3. what are the education programs

4. what about agriculture

5. what about economic development

6. what are the main challenges

7. how are they being addressed

8. what are the results so far
```

**Expected**:
- All queries should maintain Kenya context
- Query 7 should understand "they" = main challenges
- Query 8 should understand it's about results of addressing challenges in Kenya
- System should summarize earlier messages and keep recent ones in full

---

## Test 8: Implicit Topic Reference

**Purpose**: Test if the system understands implicit topic references.

```
1. tell me about USAID programs in Kenya

2. explain the health sector

3. what about education

4. and agriculture?
```

**Expected**:
- Query 2 should understand "health sector" = health sector in Kenya
- Query 3 should understand "what about education" = education in Kenya
- Query 4 should understand "and agriculture" = agriculture in Kenya

---

## Test 9: Comparison Questions

**Purpose**: Test if the system maintains context for comparison questions.

```
1. tell me about USAID programs in Kenya

2. explain health programs

3. explain education programs

4. compare them

5. which one has better outcomes
```

**Expected**:
- Query 4 should understand "them" = health vs education programs
- Query 5 should understand "which one" = health vs education programs

---

## Test 10: Clarification Follow-up

**Purpose**: Test if the system understands clarification requests.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives

3. can you explain it more simply

4. give me an example
```

**Expected**:
- Query 3 should understand "it" = health initiatives, and provide simpler explanation
- Query 4 should understand "an example" = example of health initiatives in Kenya

---

## Test 11: Multi-step Context

**Purpose**: Test if the system maintains context across multiple steps.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives

3. what are the main components

4. how are they implemented

5. what if there are challenges
```

**Expected**:
- All queries should understand they're about health initiatives in Kenya
- Query 5 should understand it's about challenges in implementing health initiatives

---

## Test 12: Topic Expansion

**Purpose**: Test if the system expands topics correctly.

```
1. tell me about USAID programs in Kenya

2. explain health programs

3. what about maternal health

4. how are they related
```

**Expected**:
- Query 2 should understand it's about health programs in Kenya
- Query 3 should understand it's about maternal health in Kenya
- Query 4 should understand "they" = health programs and maternal health, and explain their relationship

---

## Test 13: Practical Application Follow-up

**Purpose**: Test if the system maintains context for practical questions.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives

3. which communities benefit most

4. what are the benefits for them
```

**Expected**:
- Query 3 should understand it's about communities benefiting from health initiatives
- Query 4 should understand "them" = communities and "benefits" = benefits of health initiatives

---

## Test 14: Technical Deep Dive

**Purpose**: Test if the system maintains context for technical follow-ups.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives

3. what is the monitoring approach

4. how does it work

5. what metrics are used
```

**Expected**:
- Query 3 should understand it's about monitoring approach for health initiatives
- Query 4 should understand "it" = monitoring approach
- Query 5 should understand it's about metrics for monitoring health initiatives

---

## Test 15: Error Recovery

**Purpose**: Test if the system maintains context after clarification.

```
1. tell me about USAID programs in Kenya

2. explain health programs (typo)

3. I meant health initiatives

4. what are their goals
```

**Expected**:
- Query 3 should understand user is correcting/clarifying
- Query 4 should understand "their" = health initiatives goals

---

## Test 16: Summary Request

**Purpose**: Test if the system can summarize previous conversation.

```
1. tell me about USAID programs in Kenya

2. explain health programs

3. explain education programs

4. explain agriculture programs

5. can you summarize what we discussed
```

**Expected**:
- Query 5 should provide a summary of USAID programs in Kenya, including health, education, and agriculture

---

## Test 17: Cross-Reference

**Purpose**: Test if the system maintains context across different subtopics.

```
1. tell me about USAID programs in Kenya

2. explain health programs

3. explain education programs

4. how do they work together

5. which one is more important
```

**Expected**:
- Query 4 should understand "they" = health and education programs
- Query 5 should understand it's about comparing importance of health vs education programs

---

## Test 18: Practical Example Request

**Purpose**: Test if the system maintains context for example requests.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives

3. give me a real example

4. how does it work in that example
```

**Expected**:
- Query 3 should provide a real example of health initiatives in Kenya
- Query 4 should understand "it" = health initiative and "that example" = the example from query 3

---

## Test 19: Comparison Across Topics

**Purpose**: Test if the system maintains context for comparisons.

```
1. tell me about USAID programs in Kenya

2. explain health programs

3. explain education programs

4. when should each be prioritized

5. can they be combined
```

**Expected**:
- Query 4 should understand "each" = health and education programs
- Query 5 should understand "they" = health and education programs

---

## Test 20: Long Context Chain

**Purpose**: Test if the system maintains context through a long chain.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives

3. what is the implementation approach

4. and monitoring

5. how do they differ

6. which is more critical

7. what if implementation fails

8. how do we fix it
```

**Expected**:
- All queries should maintain context about health initiatives in Kenya
- Query 8 should understand "it" = implementation failure and provide fixes

---

## Test 21: Country/Region Switching

**Purpose**: Test if the system handles context when switching countries.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives

3. what about programs in Tanzania

4. how do they compare
```

**Expected**:
- Query 3 should understand it's about USAID programs in Tanzania (new context)
- Query 4 should understand "they" = programs in Kenya vs Tanzania

---

## Test 22: Sector-Specific Follow-up

**Purpose**: Test if the system maintains sector context.

```
1. tell me about USAID health programs

2. explain maternal health

3. what about child health

4. how are they related

5. which has more impact
```

**Expected**:
- Query 4 should understand "they" = maternal and child health
- Query 5 should understand it's about comparing impact of maternal vs child health programs

---

## Test 23: Program-Specific Details

**Purpose**: Test if the system maintains program-specific context.

```
1. tell me about USAID programs in Kenya

2. explain the READ program

3. what are its objectives

4. how is it implemented

5. what are the results
```

**Expected**:
- All queries should maintain READ program context
- Query 3 should understand "its" = READ program objectives
- Query 4 should understand "it" = READ program implementation
- Query 5 should understand it's about READ program results

---

## Test 24: Evaluation Follow-up

**Purpose**: Test if the system maintains context for evaluation questions.

```
1. tell me about USAID programs in Kenya

2. explain the health initiatives

3. how are they evaluated

4. what metrics are used

5. what do the results show
```

**Expected**:
- Query 3 should understand "they" = health initiatives
- Query 4 should understand it's about evaluation metrics for health initiatives
- Query 5 should understand it's about evaluation results for health initiatives

---

## Test 25: Impact Assessment

**Purpose**: Test if the system maintains context for impact questions.

```
1. tell me about USAID programs in Kenya

2. explain the education programs

3. what is their impact

4. how is it measured

5. what are the key findings
```

**Expected**:
- Query 3 should understand "their" = education programs impact
- Query 4 should understand "it" = impact measurement
- Query 5 should understand it's about key findings from impact measurement

---

## Testing Checklist

When testing, verify:

- [ ] Pronouns (it, its, they, them, this, that) are correctly resolved to USAID topics
- [ ] Implicit references are understood (e.g., "what about X" after discussing Y)
- [ ] Country/region context is maintained across queries
- [ ] Sector context (health, education, etc.) is maintained
- [ ] Program-specific context is maintained
- [ ] Follow-up questions connect to previous conversation
- [ ] Long conversations use summarization appropriately
- [ ] Context is maintained even when switching subtopics
- [ ] Comparison questions reference correct topics
- [ ] Example requests maintain context
- [ ] Clarification requests are understood
- [ ] Multi-step context chains work correctly

---

## Expected Behavior

### ✅ Good Context Maintenance
- System understands "it" refers to previous USAID topic
- System connects "explain X" to previous country/region context
- System maintains country/region across subtopics
- System summarizes older messages when conversation gets long

### ❌ Poor Context Maintenance
- System treats each query as independent
- System doesn't understand pronouns
- System loses track of country/region context
- System doesn't use conversation history

---

## Quick Test Sequence

For a quick test, use this 5-query sequence:

```
1. tell me about USAID programs in Kenya
2. explain the health initiatives
3. what about education
4. how do they compare
5. what are the main challenges
```

**Expected**: All queries should maintain Kenya context, with query 4 understanding "they" = health and education initiatives, and query 5 understanding "challenges" = challenges in Kenya programs.

---

## Notes

- Test in the **main chat feature** (not FAR Agent)
- Test with **DOCUMENT_SPECIFIC** queries (like USAID program questions)
- Test with **long conversations** (10+ exchanges) to verify summarization
- Test with **pronouns** to verify reference resolution
- Test with **implicit references** to verify context understanding
- Test with **country/region switching** to verify context handling
- Test with **sector switching** to verify context maintenance

---

## Example Good Conversation Flow

```
User: tell me about USAID programs in Kenya
Assistant: [Provides overview of USAID programs in Kenya]

User: explain the health initiatives
Assistant: [Explains health initiatives in Kenya, maintaining Kenya context]

User: what about education
Assistant: [Explains education programs in Kenya, maintaining Kenya context]

User: how do they compare
Assistant: [Compares health and education programs in Kenya, understanding "they" = both programs]

User: what are the main challenges
Assistant: [Discusses challenges in Kenya programs, maintaining full context]
```

---

## Example Poor Conversation Flow (What to Avoid)

```
User: tell me about USAID programs in Kenya
Assistant: [Provides overview]

User: explain the health initiatives
Assistant: [Explains health initiatives but loses Kenya context - talks about health in general]

User: what about education
Assistant: [Explains education but doesn't connect to previous Kenya context]

User: how do they compare
Assistant: [Doesn't understand "they" - asks for clarification or gives generic comparison]

User: what are the main challenges
Assistant: [Discusses generic challenges, not specific to Kenya programs]
```

---

## Key Testing Points

1. **Country/Region Context**: Does the system remember Kenya throughout?
2. **Sector Context**: Does it maintain health/education/agriculture context?
3. **Program Context**: Does it remember specific programs mentioned?
4. **Pronoun Resolution**: Does it correctly resolve "it", "they", "their", etc.?
5. **Implicit References**: Does it understand "what about X" references?
6. **Comparison Context**: Does it understand what's being compared?
7. **Summary Quality**: Does it summarize older messages while keeping recent context?












