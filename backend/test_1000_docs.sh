#!/bin/bash
#
# Test workflow for processing first 1000 documents
# Usage: ./test_1000_docs.sh [step]
#
# Steps:
#   1 - Create indexes and process 1000 docs
#   2 - Test retrieval
#   3 - Delete test indexes
#   all - Run all steps

set -e  # Exit on error

# Colors for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# Configuration
MAX_DOCS=1000
DENSE_INDEX="usaid-dense-demo"
SPARSE_INDEX="usaid-sparse-demo"
METADATA_INDEX="usaid-metadata-demo"

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Test Workflow: First $MAX_DOCS Documents${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

# Function to check if .env is configured
check_config() {
    if ! grep -q "MAX_FILES_TO_PROCESS=1000" .env; then
        echo -e "${YELLOW}⚠️  Updating MAX_FILES_TO_PROCESS to 1000 in .env${NC}"
        sed -i 's/MAX_FILES_TO_PROCESS=.*/MAX_FILES_TO_PROCESS=1000/' .env
    fi
    echo -e "${GREEN}✓ Configuration: Processing first $MAX_DOCS documents${NC}"
}

# Step 1: Create indexes and process documents
step1_create_indexes() {
    echo ""
    echo -e "${GREEN}========================================${NC}"
    echo -e "${GREEN}STEP 1: Create Indexes & Process Docs${NC}"
    echo -e "${GREEN}========================================${NC}"
    echo ""

    check_config

    echo -e "${YELLOW}Starting index creation...${NC}"
    echo ""

    python3 simple_index_creator.py

    echo ""
    echo -e "${GREEN}✓ STEP 1 COMPLETE${NC}"
    echo ""
    echo "Indexes created:"
    echo "  - $METADATA_INDEX (document-level)"
    echo "  - $DENSE_INDEX (chunk-level with contextual retrieval)"
    echo "  - $SPARSE_INDEX (chunk-level BM25)"
    echo ""
}

# Step 2: Test retrieval
step2_test_retrieval() {
    echo ""
    echo -e "${GREEN}========================================${NC}"
    echo -e "${GREEN}STEP 2: Test Retrieval${NC}"
    echo -e "${GREEN}========================================${NC}"
    echo ""

    if [ -f "hybrid_retriever.py" ]; then
        echo -e "${YELLOW}Running hybrid retriever test...${NC}"
        python3 hybrid_retriever.py
    else
        echo -e "${YELLOW}⚠️  hybrid_retriever.py not found, skipping retrieval test${NC}"
    fi

    if [ -f "test_end_to_end.py" ]; then
        echo ""
        echo -e "${YELLOW}Running end-to-end tests...${NC}"
        python3 test_end_to_end.py --full
    fi

    echo ""
    echo -e "${GREEN}✓ STEP 2 COMPLETE${NC}"
}

# Step 3: Delete test indexes
step3_delete_indexes() {
    echo ""
    echo -e "${GREEN}========================================${NC}"
    echo -e "${GREEN}STEP 3: Delete Test Indexes${NC}"
    echo -e "${GREEN}========================================${NC}"
    echo ""

    read -p "Are you sure you want to delete the test indexes? (yes/no): " confirm
    if [ "$confirm" != "yes" ]; then
        echo -e "${YELLOW}⚠️  Deletion cancelled${NC}"
        return
    fi

    echo ""
    echo -e "${YELLOW}Deleting test indexes...${NC}"

    # Create a Python script to delete indexes
    python3 << EOF
from pinecone import Pinecone
import os
from dotenv import load_dotenv

load_dotenv()

pc = Pinecone(api_key=os.getenv('PINECONE_API_KEY'))

indexes = ['$METADATA_INDEX', '$DENSE_INDEX', '$SPARSE_INDEX']
for index_name in indexes:
    try:
        if index_name in [idx['name'] for idx in pc.list_indexes()]:
            pc.delete_index(index_name)
            print(f"✓ Deleted: {index_name}")
        else:
            print(f"⚠️  Not found: {index_name}")
    except Exception as e:
        print(f"❌ Error deleting {index_name}: {e}")

print("\n✓ Cleanup complete")
EOF

    echo ""
    echo -e "${GREEN}✓ STEP 3 COMPLETE${NC}"
    echo ""
    echo "All test indexes have been deleted."
    echo "Ready to process full dataset with:"
    echo "  1. Update .env: MAX_FILES_TO_PROCESS=0"
    echo "  2. Run: python simple_index_creator.py"
}

# Main workflow
case "${1:-all}" in
    1)
        step1_create_indexes
        ;;
    2)
        step2_test_retrieval
        ;;
    3)
        step3_delete_indexes
        ;;
    all)
        step1_create_indexes
        step2_test_retrieval
        echo ""
        echo -e "${GREEN}========================================${NC}"
        echo -e "${GREEN}Test Workflow Complete!${NC}"
        echo -e "${GREEN}========================================${NC}"
        echo ""
        echo "Next steps:"
        echo "  - Review the test results"
        echo "  - If satisfied, delete test indexes: ./test_1000_docs.sh 3"
        echo "  - Process full dataset: Update MAX_FILES_TO_PROCESS=0 and run indexer"
        ;;
    *)
        echo "Usage: $0 [step]"
        echo ""
        echo "Steps:"
        echo "  1   - Create indexes and process 1000 docs"
        echo "  2   - Test retrieval"
        echo "  3   - Delete test indexes"
        echo "  all - Run steps 1 and 2 (default)"
        echo ""
        echo "Examples:"
        echo "  $0           # Run full test workflow"
        echo "  $0 1         # Only create indexes"
        echo "  $0 2         # Only test retrieval"
        echo "  $0 3         # Delete test indexes"
        exit 1
        ;;
esac
