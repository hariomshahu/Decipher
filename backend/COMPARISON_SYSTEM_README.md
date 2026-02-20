# Retrieval Methods Comparison System

## Overview

This comparison system allows you to test and compare **4 different retrieval methods** side-by-side for the USAID RAG system. It includes:

1. **Filter Extraction**: Auto-extract metadata filters from natural language queries using AWS Nova Pro
2. **Taxonomy Mapping**: Standardize extracted filters to USAID taxonomy
3. **4 Retrieval Methods**: Compare different retrieval strategies
4. **Web UI**: Beautiful side-by-side comparison interface

---

## 📊 The 4 Retrieval Methods

### Method 1: Dense + Sparse (No Filters)
- **What it does**: Combines semantic (dense) and keyword (sparse) search
- **No filters applied**: Searches across all documents
- **Use case**: Broad exploratory search

### Method 2: Dense + Sparse (With Filters)
- **What it does**: Same as Method 1, but filtered by metadata
- **Filters applied**: Region, country, sectors, beneficiaries, fiscal year
- **Use case**: Targeted search within specific categories

### Method 3: Metadata Index Only
- **What it does**: Searches document-level summaries and metadata
- **Document-level**: Returns whole documents, not chunks
- **Use case**: High-level document discovery

### Method 4: Hybrid (Current Method)
- **What it does**: Full pipeline with RRF fusion
- **Components**:
  - Metadata index (document-level) - weight 2x
  - Dense index (chunk-level semantic)
  - Sparse index (chunk-level keyword)
  - Reciprocal Rank Fusion (RRF)
  - Reranking
- **Use case**: Production-ready, best overall results

---

## 🚀 Quick Start

### 1. Start the API Server

```bash
cd /home/ec2-user/new-rag
python3 comparison_api.py
```

The server will start at: `http://0.0.0.0:5000`

### 2. Access the Web UI

Open your browser and navigate to:
```
http://<your-server-ip>:5000
```

Or if running locally:
```
http://localhost:5000
```

### 3. Run a Comparison

1. Enter a search query (e.g., "Agriculture projects in Kenya that helped farmers")
2. Choose auto-extract filters OR enter manual filters
3. Set number of results per method (default: 5)
4. Click "Compare Retrieval Methods"
5. View side-by-side results!

---

## 🔧 Components

### 1. Filter Extractor (`filter_extractor.py`)

Extracts metadata filters from natural language queries using AWS Nova Pro.

**Example:**
```python
from filter_extractor import FilterExtractor

extractor = FilterExtractor()
filters = extractor.extract_filters_from_query(
    "Agriculture projects in Kenya from 2023"
)
# Output:
# {
#   "country": ["Kenya"],
#   "sectors": ["Agriculture & Food Security"],
#   "fiscal_year": ["FY2023"]
# }
```

**Supported Filters:**
- `region`: Geographic region (e.g., "Sub-Saharan Africa")
- `country`: Countries (e.g., ["Kenya", "Tanzania"])
- `sectors`: Sectors (e.g., ["Education", "Agriculture & Food Security"])
- `target_beneficiaries`: Beneficiaries (e.g., ["Women", "Farmers"])
- `fiscal_year`: Fiscal years (e.g., ["FY2023", "FY2024"])

### 2. Retrieval Comparison (`retrieval_comparison.py`)

Runs all 4 retrieval methods and compares results.

**Command Line Usage:**
```bash
python3 retrieval_comparison.py
```

**Programmatic Usage:**
```python
from retrieval_comparison import RetrievalComparison

comparison = RetrievalComparison()

results = comparison.compare_all_methods(
    query="Education programs for women in Tanzania",
    auto_extract_filters=True,
    top_k=5
)

print(comparison.format_comparison_summary(results))
```

### 3. Flask API (`comparison_api.py`)

REST API server for the web UI.

**Endpoints:**

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Main comparison UI |
| `/api/compare` | POST | Run comparison |
| `/api/extract-filters` | POST | Extract filters only |
| `/api/taxonomy` | GET | Get taxonomy values |
| `/api/health` | GET | Health check |

**Example API Call:**
```bash
curl -X POST http://localhost:5000/api/compare \
  -H "Content-Type: application/json" \
  -d '{
    "query": "Health projects in Kenya",
    "auto_extract_filters": true,
    "top_k": 5
  }'
```

### 4. Web UI (`templates/comparison.html`)

Beautiful side-by-side comparison interface with:
- Query input with example queries
- Auto-extract filters toggle
- Manual filter override
- Side-by-side results for all 4 methods
- Metrics display (num results, elapsed time)
- Color-coded method cards

---

## 📋 Taxonomy Reference

### Regions
- Sub-Saharan Africa
- Middle East & North Africa
- Asia & Pacific
- Latin America & Caribbean
- Europe & Eurasia
- Global
- Multi-Regional
- unknown

### Sectors
- Agriculture & Food Security
- Democracy & Governance
- Economic Growth & Trade
- Education
- Environment & Climate Change
- Gender Equality & Women's Empowerment
- Global Health
- Humanitarian Assistance
- Water & Sanitation
- Conflict Prevention & Stabilization
- Infrastructure & Energy
- Science & Technology
- unknown

### Target Beneficiaries
- Women
- Youth
- Children
- Farmers
- Small & Medium Enterprises
- Civil Society Organizations
- Government Institutions
- Rural Communities
- Urban Communities
- Refugees & Displaced Persons
- Private Sector
- Healthcare Workers
- Teachers & Educators
- Persons with Disabilities
- Indigenous Peoples
- Elderly
- LGBTQ+ Communities
- Internally Displaced Persons
- Low-Income Communities
- Microenterprises
- Faith-Based Organizations
- Students
- Local Government
- unknown

### Countries
175+ countries across all USAID operating regions. See `filter_extractor.py` for full list.

---

## 🎯 Example Queries

Try these example queries to test the system:

1. **Agriculture + Location**
   ```
   Agriculture projects in Kenya that helped farmers with irrigation
   ```

2. **Education + Beneficiaries**
   ```
   Education programs for women and youth in Tanzania
   ```

3. **Health + Region**
   ```
   Health and sanitation projects in Latin America
   ```

4. **Multi-filter**
   ```
   Democracy and governance projects for civil society in Sub-Saharan Africa from 2023
   ```

5. **Broad search**
   ```
   Development projects that helped rural communities
   ```

---

## 📊 Understanding the Results

### Scores

Each method returns results with different score types:

- **Method 1 & 2**: `normalized_score` (0-1 range, normalized cosine similarity)
- **Method 3**: `score` (raw cosine similarity from Pinecone)
- **Method 4**: `rrf_score` (Reciprocal Rank Fusion score)

**Note**: Scores are NOT comparable across methods! They use different scoring systems.

### Metrics

Each method displays:
- **num_results**: Number of results returned
- **elapsed_time**: Time taken to retrieve results
- **dense_count/sparse_count**: Number of results from each index (Method 1 & 2)
- **metadata_count**: Number of document-level results (Method 4)

### Result Cards

Each result shows:
- **Rank**: Position in results (1-N)
- **Score**: Relevance score
- **Title**: Document title
- **Country**: Countries associated with project
- **Region**: Geographic region
- **Sectors**: Project sectors
- **Preview**: Text snippet (for chunk-level results) or summary (for document-level)

---

## 🔬 When to Use Each Method

### Use Method 1 (Dense + Sparse, No Filters) when:
- You want broad, exploratory search
- You don't know the metadata categories
- You want to see what's available across ALL documents

### Use Method 2 (Dense + Sparse, With Filters) when:
- You know exactly what metadata you want (country, sector, etc.)
- You want precise filtering
- You need chunk-level results within specific categories

### Use Method 3 (Metadata Only) when:
- You want document-level results (not chunks)
- You're looking for general document discovery
- You want faster results (single index)

### Use Method 4 (Hybrid) when:
- You want the best overall results
- You need production-quality retrieval
- You want both document-level and chunk-level insights
- You want the system to intelligently combine all signals

---

## 🛠️ Configuration

### Environment Variables

Make sure these are set in `.env`:

```bash
# Pinecone
PINECONE_API_KEY=your_key
DENSE_INDEX_NAME=usaid-dense-demo
SPARSE_INDEX_NAME=usaid-sparse-demo
METADATA_INDEX_NAME=usaid-metadata-demo

# AWS
AWS_REGION=eu-north-1
NOVA_MODEL_ID=amazon.nova-pro-v1:0

# Groq (for embeddings)
GROQ_API_KEY=your_key
```

### API Server Port

Default port is 5000. To change:

```python
# In comparison_api.py
app.run(host='0.0.0.0', port=8080, debug=True)  # Change to 8080
```

---

## 📈 Performance Tips

1. **Adjust top_k**: Lower values = faster results
2. **Use filters**: Filtering reduces search space and improves speed
3. **Method 3 is fastest**: Single index, document-level
4. **Method 4 is slowest**: Multiple indexes + RRF fusion, but best results

---

## 🐛 Troubleshooting

### "No results found"

- Check that indexes are populated (run `./test_1000_docs.sh` first)
- Try broader query or remove filters
- Check that filters match taxonomy (use auto-extract for best results)

### "Error extracting filters"

- Check AWS credentials and region
- Verify Nova Pro is available in your region
- Try simpler query

### "Connection refused"

- Make sure API server is running (`python3 comparison_api.py`)
- Check that port 5000 is not blocked by firewall
- Verify server IP address

### Slow performance

- Reduce `top_k` value
- Use Method 3 for faster results
- Check Pinecone index health
- Verify AWS region latency

---

## 🔐 Security Notes

- This is a development/testing tool
- Do NOT expose to public internet without authentication
- API has no rate limiting or authentication
- Consider adding API keys for production use

---

## 📝 Files Created

```
new-rag/
├── filter_extractor.py           # Filter extraction module
├── retrieval_comparison.py       # Comparison backend
├── comparison_api.py              # Flask API server
├── templates/
│   └── comparison.html            # Web UI
└── COMPARISON_SYSTEM_README.md    # This file
```

---

## 🎨 UI Features

- **Responsive design**: Works on desktop and mobile
- **Beautiful gradient backgrounds**
- **Color-coded method cards**
- **Real-time loading indicators**
- **Error handling with user-friendly messages**
- **Filter extraction display**
- **Hover effects on results**
- **Metrics visualization**

---

## 🚀 Next Steps

1. **Start the server**: `python3 comparison_api.py`
2. **Run some queries**: Test different retrieval methods
3. **Analyze results**: See which method works best for your use case
4. **Tune parameters**: Adjust top_k, filters, etc.
5. **Export results**: Use the JSON API for programmatic access

---

## 📚 Additional Resources

- **Anthropic Contextual Retrieval**: https://www.anthropic.com/engineering/contextual-retrieval
- **Pinecone Docs**: https://docs.pinecone.io/
- **AWS Bedrock**: https://docs.aws.amazon.com/bedrock/
- **Reciprocal Rank Fusion**: https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf

---

## 📞 Support

For issues or questions:
1. Check this README
2. Review code comments in source files
3. Check `.env` configuration
4. Verify all dependencies are installed

---

**Happy Comparing! 🎉**
