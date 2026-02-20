#!/bin/bash

# FAR Compliance Agent Setup Script
# This script processes FAR documents and creates the Pinecone index

set -e

echo "========================================"
echo "FAR Compliance Agent Setup"
echo "========================================"

# Configuration
FAR_DOCS_DIR="${FAR_DOCS_DIR:-/home/ec2-user/Rule and Regulation agent for FAR dataset}"
BACKEND_DIR="/home/ec2-user/backend"

# Colors for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# Check Python
echo -e "\n${YELLOW}Checking Python...${NC}"
if ! command -v python3 &> /dev/null; then
    echo -e "${RED}Python 3 is required but not found${NC}"
    exit 1
fi
echo -e "${GREEN}✓ Python found${NC}"

# Check required packages
echo -e "\n${YELLOW}Checking required packages...${NC}"
cd "$BACKEND_DIR"

# Install any missing packages
pip install PyPDF2 python-docx pinecone-client boto3 python-dotenv --quiet

echo -e "${GREEN}✓ Packages installed${NC}"

# Check for FAR documents
echo -e "\n${YELLOW}Checking FAR documents...${NC}"
if [ ! -d "$FAR_DOCS_DIR" ]; then
    echo -e "${RED}FAR documents directory not found: $FAR_DOCS_DIR${NC}"
    exit 1
fi

PDF_COUNT=$(find "$FAR_DOCS_DIR" -name "*.pdf" | wc -l)
if [ "$PDF_COUNT" -eq 0 ]; then
    echo -e "${RED}No PDF files found in $FAR_DOCS_DIR${NC}"
    exit 1
fi
echo -e "${GREEN}✓ Found $PDF_COUNT PDF files${NC}"

# Check environment variables
echo -e "\n${YELLOW}Checking environment variables...${NC}"
if [ -f "$BACKEND_DIR/.env" ]; then
    source "$BACKEND_DIR/.env"
fi

if [ -z "$PINECONE_API_KEY" ]; then
    echo -e "${RED}PINECONE_API_KEY not set. Please set it in .env${NC}"
    exit 1
fi
echo -e "${GREEN}✓ Environment configured${NC}"

# Process FAR documents
echo -e "\n${YELLOW}Processing FAR documents...${NC}"
echo "This may take a few minutes for large PDFs..."

python3 far_document_processor.py --source-dir "$FAR_DOCS_DIR"

if [ ! -f "$BACKEND_DIR/far_chunks.json" ]; then
    echo -e "${RED}Document processing failed - no chunks generated${NC}"
    exit 1
fi

CHUNK_COUNT=$(python3 -c "import json; print(len(json.load(open('far_chunks.json'))))")
echo -e "${GREEN}✓ Generated $CHUNK_COUNT chunks${NC}"

# Create and populate Pinecone index
echo -e "\n${YELLOW}Creating Pinecone index and uploading chunks...${NC}"
echo "This may take several minutes..."

python3 far_index_builder.py --all --source-dir "$FAR_DOCS_DIR"

# Verify index
echo -e "\n${YELLOW}Verifying index...${NC}"
python3 -c "
from far_index_builder import FARIndexBuilder, FAR_INDEX_NAME
builder = FARIndexBuilder()
if builder.connect_to_index(FAR_INDEX_NAME):
    stats = builder.get_index_stats()
    print(f'Index vectors: {stats.get(\"total_vectors\", 0)}')
"

echo -e "\n${GREEN}========================================"
echo "FAR Agent Setup Complete!"
echo "========================================"
echo -e "${NC}"
echo "Next steps:"
echo "1. Start the backend: python app.py"
echo "2. Start the frontend: cd ../frontend && npm run dev"
echo "3. Navigate to: http://localhost:5173/far"
echo ""
echo "Test the API:"
echo "  curl http://localhost:5000/api/far/health"
echo ""






