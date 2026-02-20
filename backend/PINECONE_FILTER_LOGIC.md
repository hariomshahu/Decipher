# Pinecone Filter Logic - Multiple Values

## ✅ Current Implementation: OR within field, AND across fields

### How Multiple Values Are Handled

When multiple values are extracted for the same metadata field, they are combined using **OR logic** (match ANY of the values).

When multiple different fields are specified, they are combined using **AND logic** (match ALL fields).

---

## 📊 Filter Logic Breakdown

### 1. Within Same Field: OR Logic

**Example:**
```python
filters = {
    'country': ['Kenya', 'Tanzania']
}
```

**Pinecone Filter:**
```json
{
  "country": {"$in": ["Kenya", "Tanzania"]}
}
```

**Meaning:** Matches documents that have **Kenya OR Tanzania** in their country field.

**Result:** Documents from Kenya, documents from Tanzania, or documents from both.

---

### 2. Across Different Fields: AND Logic

**Example:**
```python
filters = {
    'country': ['Kenya'],
    'sectors': ['Education']
}
```

**Pinecone Filter:**
```json
{
  "$and": [
    {"country": {"$in": ["Kenya"]}},
    {"sectors": {"$in": ["Education"]}}
  ]
}
```

**Meaning:** Matches documents that have **Kenya AND Education**.

**Result:** Only documents from Kenya about Education.

---

### 3. Combined: OR within field, AND across fields

**Example:**
```python
filters = {
    'country': ['Kenya', 'Tanzania'],
    'sectors': ['Education', 'Health']
}
```

**Pinecone Filter:**
```json
{
  "$and": [
    {"country": {"$in": ["Kenya", "Tanzania"]}},
    {"sectors": {"$in": ["Education", "Health"]}}
  ]
}
```

**Meaning:** Matches documents where:
- (country = Kenya **OR** Tanzania) **AND**
- (sectors = Education **OR** Health)

**Result:** Documents that match:
- Kenya + Education ✅
- Kenya + Health ✅
- Tanzania + Education ✅
- Tanzania + Health ✅

**Does NOT match:**
- Kenya + Agriculture ❌ (wrong sector)
- Uganda + Education ❌ (wrong country)

---

## 🔍 Code Implementation

### Location: `hybrid_retriever.py` - `build_filter()` method

```python
# Array filters (use $in) - OR logic within field
if filters.get('country'):
    if isinstance(filters['country'], list):
        # Match any of the specified countries
        filter_clauses.append({'country': {'$in': filters['country']}})

# Combine with $and if multiple filters - AND logic across fields
if len(filter_clauses) > 1:
    return {'$and': filter_clauses}
```

---

## ✅ Summary

| Scenario | Logic | Example |
|----------|-------|---------|
| **Multiple values, same field** | **OR** | `country: ['Kenya', 'Tanzania']` → Kenya **OR** Tanzania |
| **Multiple fields** | **AND** | `country: ['Kenya']` + `sectors: ['Education']` → Kenya **AND** Education |
| **Combined** | **OR within, AND across** | `country: ['Kenya', 'Tanzania']` + `sectors: ['Education']` → (Kenya **OR** Tanzania) **AND** Education |

---

## 🎯 This is the Correct Behavior

**Why OR within field?**
- User says "projects in Kenya or Tanzania" → should find documents from either country
- User says "education or health projects" → should find documents about either sector

**Why AND across fields?**
- User says "education projects in Kenya" → should find documents that are BOTH in Kenya AND about education
- More precise filtering = better results

---

## 💡 Example Query Flow

**User Query:** "Education and health projects in Kenya and Tanzania"

**Extracted Filters:**
```python
{
    'country': ['Kenya', 'Tanzania'],
    'sectors': ['Education', 'Health']
}
```

**Pinecone Filter:**
```json
{
  "$and": [
    {"country": {"$in": ["Kenya", "Tanzania"]}},
    {"sectors": {"$in": ["Education", "Health"]}}
  ]
}
```

**Matches:**
- ✅ Documents from Kenya about Education
- ✅ Documents from Kenya about Health
- ✅ Documents from Tanzania about Education
- ✅ Documents from Tanzania about Health
- ✅ Documents from Kenya about both Education and Health
- ❌ Documents from Uganda about Education (wrong country)
- ❌ Documents from Kenya about Agriculture (wrong sector)

This is the expected and correct behavior! 🎯







