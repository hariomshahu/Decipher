# Retrieval Comparison System - Quick Start Guide

## 🎯 What You Got

A **complete side-by-side comparison system** to test 4 different retrieval methods for your USAID RAG application.

---

## 🚀 5-Minute Quick Start

### Step 1: Start the Server

```bash
cd /home/ec2-user/new-rag
./start_comparison_ui.sh
```

Or manually:
```bash
python3 comparison_api.py
```

### Step 2: Open in Browser

```
http://<your-server-ip>:5000
```

Or locally:
```
http://localhost:5000
```

### Step 3: Run a Comparison

1. **Enter query**: "Agriculture projects in Kenya that helped farmers"
2. **Uncheck "Auto-extract filters"** (Nova Pro not configured yet)
3. **Check "Use manual filters"**
4. **Enter filters**:
   - Country: `Kenya`
   - Sectors: `Agriculture & Food Security`
   - Beneficiaries: `Farmers`
5. **Click "Compare Retrieval Methods"**
6. **View results side-by-side!**

---

## 📊 The 4 Methods

| # | Method | What It Does | When to Use |
|---|--------|--------------|-------------|
| 1 | Dense + Sparse (No Filters) | Broad search across all docs | Exploration, "show me everything" |
| 2 | Dense + Sparse (With Filters) | Filtered semantic + keyword | "I know what I want" |
| 3 | Metadata Only | Document summaries only | Fast document discovery |
| 4 | Hybrid (Current) | Full pipeline with RRF fusion | Production, best quality |

---

## 🎨 UI Features

- ✨ **Side-by-side comparison** of all 4 methods
- 🎯 **Color-coded results** for easy distinction
- 📊 **Metrics dashboard** (time, result counts)
- 🔧 **Manual filter input** (works immediately)
- 📝 **Example queries** pre-populated
- ⚡ **Real-time loading indicators**
- 📱 **Responsive design** (works on mobile)

---

## 📝 Example Queries

### 1. Location-Based
```
Query: "Projects in Tanzania"
Filters:
  Country: Tanzania
```

### 2. Sector-Based
```
Query: "Education programs for youth"
Filters:
  Sectors: Education
  Beneficiaries: Youth
```

### 3. Multi-Dimensional
```
Query: "Health projects for women in Sub-Saharan Africa"
Filters:
  Region: Sub-Saharan Africa
  Sectors: Global Health
  Beneficiaries: Women
```

### 4. Time-Bound
```
Query: "Democracy projects from 2023"
Filters:
  Sectors: Democracy & Governance
  Fiscal Year: FY2023
```

---

## 🎓 How to Interpret Results

### Scores
- **Method 1 & 2**: `normalized_score` (0-1 range)
- **Method 3**: `score` (raw cosine similarity)
- **Method 4**: `rrf_score` (Reciprocal Rank Fusion)

**Note**: Scores are NOT comparable across methods!

### Result Cards
Each result shows:
- **Rank**: Position (1-N)
- **Score**: Relevance score
- **Title**: Document title
- **Country/Region/Sectors**: Metadata tags
- **Preview**: Text snippet or summary

### Metrics
- **num_results**: How many results found
- **elapsed_time**: Time in seconds
- **Source counts**: Number from each index

---

## 🔧 Customization

### Adjust Number of Results

Change the "Number of Results per Method" field (default: 5, max: 20)

### Use Different Filters

Available filter fields:
- **Region**: Single value (e.g., "Sub-Saharan Africa")
- **Countries**: Comma-separated (e.g., "Kenya, Tanzania")
- **Sectors**: Comma-separated (e.g., "Education, Agriculture & Food Security")
- **Beneficiaries**: Comma-separated (e.g., "Women, Youth")
- **Fiscal Years**: Comma-separated (e.g., "FY2023, FY2024")

---

## 💡 Pro Tips

1. **Start broad** (Method 1) then narrow down (Method 2)
2. **Use Method 3** for quick document finding
3. **Use Method 4** when quality matters most
4. **Compare all 4** to understand trade-offs
5. **Adjust top_k** based on needs (5 for precision, 10-20 for recall)
6. **Use filters strategically** - not too many, not too few

---

## 🐛 Troubleshooting

### "No results found"
- Indexes may still be populating (wait for background process)
- Try removing filters or using Method 1
- Check that filter values match taxonomy

### "Connection refused"
- Make sure server is running (`./start_comparison_ui.sh`)
- Check port 5000 is not blocked
- Verify correct IP address

### Slow response
- Reduce top_k value
- Use Method 3 (fastest)
- Check network connection

---

## 📁 Files

```
📦 Comparison System
├── 🚀 start_comparison_ui.sh         # Launch script
├── 🌐 comparison_api.py               # API server
├── 🧠 retrieval_comparison.py         # Comparison engine
├── 🔍 filter_extractor.py             # Filter extraction
├── 📄 templates/comparison.html       # Web UI
├── 📚 COMPARISON_SYSTEM_README.md     # Full docs
├── 📝 COMPARISON_SUMMARY.md           # Overview
└── ⚡ COMPARISON_QUICK_START.md       # This file
```

---

## 🎯 What's Next?

1. ✅ **Test different queries** with the UI
2. ✅ **Compare methods** to see which works best
3. ✅ **Adjust parameters** (top_k, filters)
4. ✅ **Wait for full indexing** (background process)
5. ✅ **Scale to production** with Method 4

---

## 📞 Need Help?

1. **Check [COMPARISON_SYSTEM_README.md](COMPARISON_SYSTEM_README.md)** for detailed docs
2. **Check [COMPARISON_SUMMARY.md](COMPARISON_SUMMARY.md)** for overview
3. **Review code comments** in source files
4. **Verify `.env` configuration**

---

## 🎉 You're Ready!

Run `./start_comparison_ui.sh` and start comparing retrieval methods!

**Happy Testing! 🚀**
