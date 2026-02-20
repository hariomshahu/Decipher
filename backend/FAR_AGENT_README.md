# FAR Compliance Agent

A comprehensive RAG-powered agent for Federal Acquisition Regulation (FAR) compliance support.

## 🎯 Features

### 🧠 **Contextual Retrieval (Anthropic's Approach)**
The FAR Agent uses **Contextual Retrieval** to significantly improve search accuracy:
- Each chunk is enriched with AI-generated context before embedding
- Context situates the chunk within the FAR document structure
- **49% reduction in failed retrievals** compared to basic chunking (per Anthropic research)

Example contextual chunk:
```
This chunk from FAR Part 31.205-6 addresses compensation costs for 
government contractors. It specifies the allowability conditions for
employee salaries, bonuses, and incentive compensation under cost-
reimbursement contracts.

---

[Original chunk text here...]
```

### 1. **Regulatory Q&A Chat**
- Answer questions about FAR, DFARS, and contract clauses
- Cite specific FAR sections and regulations
- Provide practical guidance for contractors

### 2. **Document Analysis**
- Upload contracts, RFPs, PWS, SOW, and modifications
- Automatically identify FAR/DFARS clauses
- Highlight compliance obligations and requirements
- Flag risk areas and unusual requirements

### 3. **Cost Allowability Checker**
- Determine if costs are allowable under FAR Part 31
- Provide specific FAR citations
- Note conditions and documentation requirements

### 4. **Audit Preparation Checklists**
- Generate checklists for: DCAA, DCMA, CPSR, Property, Cybersecurity, Small Business, CAS, Estimating
- Map to specific FAR requirements
- Include common deficiencies to avoid

## 📁 Files Created

```
backend/
├── far_document_processor.py   # PDF processing and chunking
├── far_index_builder.py        # Pinecone index creation
├── far_agent_api.py            # Flask API endpoints
└── FAR_AGENT_README.md         # This file

frontend/src/components/
└── FARAgent.jsx                # React frontend component
```

## 🚀 Quick Start

### Step 1: Process FAR Documents

```bash
cd /home/ec2-user/backend

# Process all PDFs in the FAR dataset folder
python far_document_processor.py \
  --source-dir "/home/ec2-user/Rule and Regulation agent for FAR dataset"
```

This will:
- Extract text from all FAR PDFs
- Parse sections, parts, and clauses
- Create intelligent chunks
- Export to `far_chunks.json`

### Step 2: Create Pinecone Index

```bash
# Create index and upload chunks (full pipeline)
python far_index_builder.py --all \
  --source-dir "/home/ec2-user/Rule and Regulation agent for FAR dataset"
```

Or step by step:
```bash
# Create index only
python far_index_builder.py --create-index

# Index chunks (after processing)
python far_index_builder.py --index --chunks-file far_chunks.json
```

### Step 3: Start the API Server

```bash
# The FAR routes are automatically registered when you start app.py
python app.py
```

### Step 4: Access the Frontend

Navigate to `http://localhost:5173/far` (or your frontend URL)

## 📡 API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/far/chat/stream` | POST | Stream FAR Q&A responses (SSE) |
| `/api/far/analyze` | POST | Analyze uploaded document |
| `/api/far/checklist` | POST | Generate compliance checklist |
| `/api/far/allowability` | POST | Check cost allowability |
| `/api/far/upload` | POST | Upload contract document |
| `/api/far/health` | GET | Health check |

### Example: Chat Request

```bash
curl -X POST http://localhost:5000/api/far/chat/stream \
  -H "Content-Type: application/json" \
  -d '{
    "query": "What costs are unallowable under FAR Part 31?",
    "history": [],
    "uploaded_files": []
  }'
```

### Example: Check Allowability

```bash
curl -X POST http://localhost:5000/api/far/allowability \
  -H "Content-Type: application/json" \
  -d '{
    "cost_description": "Executive bonus based on stock price performance"
  }'
```

### Example: Generate Checklist

```bash
curl -X POST http://localhost:5000/api/far/checklist \
  -H "Content-Type: application/json" \
  -d '{
    "audit_type": "dcaa",
    "contract_info": ""
  }'
```

## 🔧 Configuration

### Environment Variables

Add to your `.env` file:

```bash
# FAR Index (Pinecone)
FAR_INDEX_NAME=far-compliance-index

# Contextual Retrieval (recommended: keep enabled)
FAR_CONTEXTUAL_RETRIEVAL=true

# AWS Nova model for context generation (auto-detected from region)
NOVA_MODEL_ID=us.amazon.nova-pro-v1:0

# Existing variables still needed:
PINECONE_API_KEY=your_key
AWS_REGION=us-east-1
```

### Contextual Retrieval Options

| Variable | Default | Description |
|----------|---------|-------------|
| `FAR_CONTEXTUAL_RETRIEVAL` | `true` | Enable Anthropic's contextual retrieval |
| `NOVA_MODEL_ID` | Auto-detected | Nova Pro model for context generation |

**Recommendation**: Keep contextual retrieval enabled for best results.

### Pinecone Index Specs

- **Dimension**: 1024 (Titan Embed v2)
- **Metric**: Cosine
- **Cloud**: AWS Serverless (us-east-1)

## 📊 FAR Document Structure

The processor handles these FAR components:

| Part | Description |
|------|-------------|
| Parts 1-30 | General Acquisition Policies |
| Part 31 | Cost Principles (Allowability) |
| Part 32-51 | Contract Administration |
| Part 52 | Clauses & Provisions |
| Part 53 | Forms |

## 🧠 Knowledge Base Coverage

Based on the 3 PDFs provided:

1. **FAR.pdf** (~413K lines) - Complete FAR text
2. **Part 52** (~37K lines) - All contract clauses
3. **Part 53** (~2.5K lines) - Standard forms

### Expected Chunks

- FAR Parts 1-53: ~2,000-5,000 chunks
- Part 52 Clauses: ~1,000-2,000 chunks
- Part 53 Forms: ~100-200 chunks

## 🎨 Frontend Features

The FAR Agent UI includes:

1. **Chat Tab** - Interactive Q&A with:
   - Sample questions
   - Source citations
   - Follow-up suggestions
   - Document upload

2. **Analyze Tab** - Contract analysis:
   - Upload contracts/RFPs
   - Get compliance breakdown
   - Identify key clauses

3. **Checklist Tab** - Audit preparation:
   - Select audit type
   - Generate FAR-aligned checklist
   - Common deficiencies

4. **Allowability Tab** - Cost checking:
   - Describe any cost
   - Get FAR Part 31 determination
   - Documentation guidance

## 🔒 Security Notes

- Document uploads are processed in memory (not stored permanently)
- All LLM calls use AWS Bedrock (Nova Pro)
- Pinecone data is stored in AWS us-east-1

## 📈 Future Enhancements

Planned features:
- [ ] Contract version comparison
- [ ] DFARS supplement integration
- [ ] Agency-specific supplements
- [ ] POA&M tracking for cybersecurity
- [ ] Risk register generation
- [ ] Compliance calendar

## 🐛 Troubleshooting

### "Index not found" Error
```bash
python far_index_builder.py --create-index
```

### "No chunks generated" Error
Check that PDFs are readable:
```bash
ls -la "/home/ec2-user/Rule and Regulation agent for FAR dataset/"
```

### Slow responses
- Increase Pinecone pod size
- Reduce `top_k` in searches
- Enable query caching

---

Built with ❤️ for Government Contractors






