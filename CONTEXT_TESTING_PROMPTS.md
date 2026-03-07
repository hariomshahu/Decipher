# Conversation Context Testing Prompts

## Test Suite: Natural Conversational Prompts

Use these prompts in sequence to test if conversation context is being maintained properly.

---

## Test 1: Basic Follow-up with Pronoun

**Purpose**: Test if the system understands pronouns refer to previous topics.

```
1. what is machine learning

2. tell me more about it

3. how does it work in practice
```

**Expected**: 
- Query 2 should understand "it" = machine learning
- Query 3 should understand "it" = machine learning and answer about how ML works in practice

---

## Test 2: Follow-up Without Explicit Reference

**Purpose**: Test if the system understands implicit follow-ups.

```
1. what is machine learning

2. explain supervised learning

3. what about unsupervised learning

4. and reinforcement learning?
```

**Expected**:
- Query 2 should understand it's about ML supervised learning
- Query 3 should understand it's about ML unsupervised learning
- Query 4 should understand it's about ML reinforcement learning

---

## Test 3: Topic Progression

**Purpose**: Test if the system maintains context through topic progression.

```
1. what is machine learning

2. explain data preprocessing

3. what about feature selection

4. explain real world applications
```

**Expected**:
- Query 2 should understand it's about data preprocessing for ML
- Query 3 should understand it's about feature selection for ML
- Query 4 should understand it's about ML real-world applications (not just feature selection applications)

---

## Test 4: Detailed Follow-up

**Purpose**: Test if the system understands "explain in detail" refers to main topic.

```
1. what is machine learning

2. explain algorithm selection in detail

3. explain real world application in more detail
```

**Expected**:
- Query 3 should understand "real world application" = ML applications (main topic), not algorithm selection applications

---

## Test 5: Multiple References

**Purpose**: Test if the system handles multiple references in one query.

```
1. what is machine learning

2. explain supervised and unsupervised learning

3. how do they differ

4. which one is better
```

**Expected**:
- Query 3 should understand "they" = supervised and unsupervised learning
- Query 4 should understand "which one" = supervised vs unsupervised learning

---

## Test 6: Context Switching

**Purpose**: Test if the system maintains context when switching subtopics.

```
1. what is machine learning

2. explain data preprocessing

3. what are the types of preprocessing

4. explain feature selection

5. what are its benefits
```

**Expected**:
- Query 5 should understand "its" = feature selection benefits (not data preprocessing benefits)

---

## Test 7: Long Conversation

**Purpose**: Test if context is maintained in longer conversations (should use summary).

```
1. what is machine learning

2. explain supervised learning

3. explain unsupervised learning

4. explain reinforcement learning

5. explain data preprocessing

6. explain feature selection

7. explain algorithm selection

8. explain real world applications

9. what are the challenges
```

**Expected**:
- Query 9 should understand "challenges" = challenges in ML (main topic), with context from all previous queries
- System should summarize earlier messages and keep recent ones in full

---

## Test 8: Implicit Topic Reference

**Purpose**: Test if the system understands implicit topic references.

```
1. what is machine learning

2. explain how it's used in healthcare

3. what about finance

4. and marketing?
```

**Expected**:
- Query 2 should understand "it" = machine learning in healthcare
- Query 3 should understand "what about finance" = ML in finance
- Query 4 should understand "and marketing" = ML in marketing

---

## Test 9: Comparison Questions

**Purpose**: Test if the system maintains context for comparison questions.

```
1. what is machine learning

2. explain supervised learning

3. explain unsupervised learning

4. compare them

5. which one should I use
```

**Expected**:
- Query 4 should understand "them" = supervised vs unsupervised learning
- Query 5 should understand "which one" = supervised vs unsupervised learning

---

## Test 10: Clarification Follow-up

**Purpose**: Test if the system understands clarification requests.

```
1. what is machine learning

2. explain data preprocessing

3. can you explain it more simply

4. give me an example
```

**Expected**:
- Query 3 should understand "it" = data preprocessing, and provide simpler explanation
- Query 4 should understand "an example" = example of data preprocessing

---

## Test 11: Multi-step Context

**Purpose**: Test if the system maintains context across multiple steps.

```
1. what is machine learning

2. explain the training process

3. what data is needed

4. how much data

5. what if I don't have enough
```

**Expected**:
- All queries should understand they're about ML training process
- Query 5 should understand it's about not having enough data for ML training

---

## Test 12: Topic Expansion

**Purpose**: Test if the system expands topics correctly.

```
1. what is machine learning

2. explain neural networks

3. what about deep learning

4. how are they related
```

**Expected**:
- Query 2 should understand it's about neural networks in ML context
- Query 3 should understand it's about deep learning in ML context
- Query 4 should understand "they" = neural networks and deep learning, and explain their relationship

---

## Test 13: Practical Application Follow-up

**Purpose**: Test if the system maintains context for practical questions.

```
1. what is machine learning

2. explain real world applications

3. which industries use it most

4. what are the benefits for businesses
```

**Expected**:
- Query 3 should understand "it" = machine learning
- Query 4 should understand it's about ML benefits for businesses

---

## Test 14: Technical Deep Dive

**Purpose**: Test if the system maintains context for technical follow-ups.

```
1. what is machine learning

2. explain gradient descent

3. how does it work

4. what are the variants

5. which one is faster
```

**Expected**:
- Query 3 should understand "it" = gradient descent
- Query 4 should understand "variants" = gradient descent variants
- Query 5 should understand "which one" = gradient descent variants

---

## Test 15: Error Recovery

**Purpose**: Test if the system maintains context after clarification.

```
1. what is machine learning

2. explain preprocessing (typo)

3. I meant data preprocessing

4. what are its steps
```

**Expected**:
- Query 3 should understand user is correcting/clarifying
- Query 4 should understand "its" = data preprocessing steps

---

## Test 16: Summary Request

**Purpose**: Test if the system can summarize previous conversation.

```
1. what is machine learning

2. explain supervised learning

3. explain unsupervised learning

4. explain reinforcement learning

5. can you summarize what we discussed
```

**Expected**:
- Query 5 should provide a summary of ML, supervised, unsupervised, and reinforcement learning

---

## Test 17: Cross-Reference

**Purpose**: Test if the system maintains context across different subtopics.

```
1. what is machine learning

2. explain data preprocessing

3. explain feature selection

4. how do they work together

5. which comes first
```

**Expected**:
- Query 4 should understand "they" = data preprocessing and feature selection
- Query 5 should understand it's about the order of data preprocessing and feature selection

---

## Test 18: Practical Example Request

**Purpose**: Test if the system maintains context for example requests.

```
1. what is machine learning

2. explain recommendation systems

3. give me a real example

4. how does it work in that example
```

**Expected**:
- Query 3 should provide a real example of ML recommendation systems
- Query 4 should understand "it" = recommendation system and "that example" = the example from query 3

---

## Test 19: Comparison Across Topics

**Purpose**: Test if the system maintains context for comparisons.

```
1. what is machine learning

2. explain supervised learning

3. explain unsupervised learning

4. when should I use each

5. can I combine them
```

**Expected**:
- Query 4 should understand "each" = supervised and unsupervised learning
- Query 5 should understand "them" = supervised and unsupervised learning

---

## Test 20: Long Context Chain

**Purpose**: Test if the system maintains context through a long chain.

```
1. what is machine learning

2. explain the training process

3. what about validation

4. and testing

5. how do they differ

6. which is most important

7. what if validation fails

8. how do I fix it
```

**Expected**:
- All queries should maintain context about ML training/validation/testing
- Query 8 should understand "it" = validation failure and provide fixes

---

## Testing Checklist

When testing, verify:

- [ ] Pronouns (it, its, they, them, this, that) are correctly resolved
- [ ] Implicit references are understood (e.g., "what about X" after discussing Y)
- [ ] Main topic is maintained across subtopics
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
- System understands "it" refers to machine learning
- System connects "explain X" to previous topics
- System maintains main topic across subtopics
- System summarizes older messages when conversation gets long

### ❌ Poor Context Maintenance
- System treats each query as independent
- System doesn't understand pronouns
- System loses track of main topic
- System doesn't use conversation history

---

## Quick Test Sequence

For a quick test, use this 5-query sequence:

```
1. what is machine learning
2. explain data preprocessing
3. what about feature selection
4. explain real world applications
5. what are the challenges
```

**Expected**: All queries should maintain ML context, with query 5 understanding "challenges" = ML challenges (not just feature selection challenges).

---

## Notes

- Test in the **main chat feature** (not FAR Agent)
- Test with **GENERAL_KNOWLEDGE** queries (like ML questions)
- Test with **DOCUMENT_SPECIFIC** queries (like USAID program questions)
- Test with **long conversations** (10+ exchanges) to verify summarization
- Test with **pronouns** to verify reference resolution
- Test with **implicit references** to verify context understanding












