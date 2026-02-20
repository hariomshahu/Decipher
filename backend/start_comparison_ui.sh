#!/bin/bash
#
# Quick Start Script for Retrieval Comparison UI
#

set -e

# Colors
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Retrieval Comparison System${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

# Check dependencies
echo -e "${YELLOW}Checking dependencies...${NC}"

if ! python3 -c "import flask" 2>/dev/null; then
    echo -e "${YELLOW}Installing Flask...${NC}"
    pip3 install flask flask-cors --quiet
fi

if ! python3 -c "import pinecone" 2>/dev/null; then
    echo -e "${YELLOW}⚠️  Pinecone not installed. Install with: pip3 install pinecone-client${NC}"
fi

if ! python3 -c "import boto3" 2>/dev/null; then
    echo -e "${YELLOW}⚠️  Boto3 not installed. Install with: pip3 install boto3${NC}"
fi

echo -e "${GREEN}✓ Dependencies OK${NC}"
echo ""

# Check .env file
if [ ! -f ".env" ]; then
    echo -e "${YELLOW}⚠️  .env file not found!${NC}"
    echo "Create .env with required credentials:"
    echo "  - PINECONE_API_KEY"
    echo "  - AWS credentials"
    echo "  - GROQ_API_KEY"
    exit 1
fi

echo -e "${GREEN}✓ Environment configuration found${NC}"
echo ""

# Get server IP
SERVER_IP=$(hostname -I | awk '{print $1}')

# Start the server
echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}Starting Comparison API Server...${NC}"
echo -e "${BLUE}========================================${NC}"
echo ""
echo -e "${GREEN}Access the UI at:${NC}"
echo -e "  Local:  ${YELLOW}http://localhost:5000${NC}"
echo -e "  Network: ${YELLOW}http://$SERVER_IP:5000${NC}"
echo ""
echo -e "${GREEN}Available Methods:${NC}"
echo "  1. Dense + Sparse (No Filters)"
echo "  2. Dense + Sparse (With Filters)"
echo "  3. Metadata Index Only"
echo "  4. Hybrid (Current Method)"
echo ""
echo -e "${BLUE}========================================${NC}"
echo "Press Ctrl+C to stop the server"
echo -e "${BLUE}========================================${NC}"
echo ""

# Run the Flask app
python3 comparison_api.py
