#!/usr/bin/env python3
"""
Verification Script - Test all critical fixes before 90K indexing
"""

import boto3
import json
import os
from dotenv import load_dotenv
from pinecone import Pinecone

load_dotenv()

print("="*80)
print("VERIFICATION SCRIPT - Testing All Critical Fixes")
print("="*80)

# Test 1: Check environment variables
print("\n1️⃣  Testing Environment Configuration...")
print("-"*80)

AWS_REGION = os.getenv('AWS_REGION')
S3_BUCKET = os.getenv('S3_BUCKET')
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
DENSE_INDEX = os.getenv('DENSE_INDEX_NAME')
SPARSE_INDEX = os.getenv('SPARSE_INDEX_NAME')
METADATA_INDEX = os.getenv('METADATA_INDEX_NAME')
NOVA_MODEL_ID = os.getenv('NOVA_MODEL_ID')
CONTEXTUAL_ENABLED = os.getenv('CONTEXTUAL_RETRIEVAL_ENABLED', 'false').lower() == 'true'
MAX_FILES = int(os.getenv('MAX_FILES_TO_PROCESS', '0'))

print(f"✓ AWS Region: {AWS_REGION}")
print(f"✓ S3 Bucket: {S3_BUCKET}")
print(f"✓ Pinecone API Key: {'***' + PINECONE_API_KEY[-8:] if PINECONE_API_KEY else 'MISSING'}")
print(f"✓ Dense Index: {DENSE_INDEX}")
print(f"✓ Sparse Index: {SPARSE_INDEX}")
print(f"✓ Metadata Index: {METADATA_INDEX}")
print(f"✓ Nova Model ID: {NOVA_MODEL_ID}")
print(f"✓ Contextual Retrieval: {'ENABLED ✓' if CONTEXTUAL_ENABLED else 'DISABLED ❌'}")
print(f"✓ Max Files: {MAX_FILES if MAX_FILES > 0 else 'UNLIMITED (all files)'}")

# Check for critical issues
issues = []

if not AWS_REGION:
    issues.append("AWS_REGION not set")
if not PINECONE_API_KEY:
    issues.append("PINECONE_API_KEY not set")
if DENSE_INDEX.endswith('-demo') or SPARSE_INDEX.endswith('-demo') or METADATA_INDEX.endswith('-demo'):
    issues.append("⚠️  Still using -demo indexes (should be -prod for 90K files)")
if not NOVA_MODEL_ID or 'amazon.nova-pro' not in NOVA_MODEL_ID:
    issues.append("NOVA_MODEL_ID missing or invalid")
if not CONTEXTUAL_ENABLED:
    issues.append("❌ CRITICAL: Contextual retrieval is DISABLED (must be enabled)")

# Test 2: Check Nova Model ID format
print("\n2️⃣  Testing Nova Model ID Format...")
print("-"*80)

region_prefix = AWS_REGION.split('-')[0] if AWS_REGION else 'unknown'
expected_model = f"{region_prefix}.amazon.nova-pro-v1:0"

if NOVA_MODEL_ID == expected_model:
    print(f"✓ Nova Model ID is CORRECT: {NOVA_MODEL_ID}")
    print(f"  Matches expected format for region {AWS_REGION}")
elif NOVA_MODEL_ID.startswith(region_prefix + '.'):
    print(f"✓ Nova Model ID has correct prefix: {NOVA_MODEL_ID}")
else:
    print(f"❌ Nova Model ID is WRONG: {NOVA_MODEL_ID}")
    print(f"  Expected: {expected_model}")
    issues.append(f"Nova Model ID should be {expected_model}")

# Test 3: Test AWS Bedrock connectivity
print("\n3️⃣  Testing AWS Bedrock Connection...")
print("-"*80)

try:
    bedrock = boto3.client('bedrock-runtime', region_name=AWS_REGION)

    # Test Titan embedding
    print("Testing Titan Embedding API...")
    body = json.dumps({
        "inputText": "Test embedding",
        "dimensions": 1024,
        "normalize": True
    })

    response = bedrock.invoke_model(
        modelId='amazon.titan-embed-text-v2:0',
        contentType='application/json',
        accept='application/json',
        body=body
    )

    result = json.loads(response['body'].read())
    if 'embedding' in result and len(result['embedding']) == 1024:
        print("✓ Titan Embedding API: Working")
    else:
        print("❌ Titan Embedding API: Invalid response")
        issues.append("Titan embedding API failed")

except Exception as e:
    print(f"❌ AWS Bedrock Connection FAILED: {e}")
    issues.append(f"Cannot connect to Bedrock: {e}")

# Test 4: Test Nova Pro connectivity
print("\n4️⃣  Testing AWS Nova Pro Connection...")
print("-"*80)

try:
    print(f"Testing Nova Pro with model ID: {NOVA_MODEL_ID}")

    # Use Converse API (correct format for Nova Pro)
    response = bedrock.converse(
        modelId=NOVA_MODEL_ID,
        messages=[
            {
                "role": "user",
                "content": [{"text": "Say 'test' and nothing else"}]
            }
        ],
        inferenceConfig={
            "maxTokens": 10,
            "temperature": 0.1
        }
    )

    # Converse API returns dict directly, not JSON string
    if 'output' in response:
        print("✓ Nova Pro API: Working")
        print(f"  Response: {response['output']['message']['content'][0]['text'][:50]}")
    else:
        print("❌ Nova Pro API: Invalid response")
        issues.append("Nova Pro API failed")

except Exception as e:
    print(f"❌ Nova Pro Connection FAILED: {e}")
    issues.append(f"Cannot connect to Nova Pro: {e}")
    print("\nPossible fixes:")
    print(f"  1. Check model ID in .env: {NOVA_MODEL_ID}")
    print(f"  2. Expected format for {AWS_REGION}: {expected_model}")
    print("  3. Verify AWS credentials have Bedrock permissions")

# Test 5: Test Pinecone connection
print("\n5️⃣  Testing Pinecone Connection...")
print("-"*80)

try:
    pc = Pinecone(api_key=PINECONE_API_KEY)
    indexes = [idx['name'] for idx in pc.list_indexes()]

    print(f"✓ Pinecone Connection: Working")
    print(f"  Found {len(indexes)} indexes")

    # Check if our indexes exist
    for idx_name in [DENSE_INDEX, SPARSE_INDEX, METADATA_INDEX]:
        if idx_name in indexes:
            print(f"  ✓ {idx_name}: EXISTS")
        else:
            print(f"  ⚠️  {idx_name}: NOT FOUND (will be created)")

except Exception as e:
    print(f"❌ Pinecone Connection FAILED: {e}")
    issues.append(f"Cannot connect to Pinecone: {e}")

# Test 6: Test S3 connection
print("\n6️⃣  Testing S3 Connection...")
print("-"*80)

try:
    s3_client = boto3.client('s3', region_name=AWS_REGION)

    # List objects (limit to 10)
    response = s3_client.list_objects_v2(
        Bucket=S3_BUCKET,
        Prefix=os.getenv('S3_PREFIX', 'docs/'),
        MaxKeys=10
    )

    if 'Contents' in response:
        doc_count = response['KeyCount']
        print(f"✓ S3 Connection: Working")
        print(f"  Found documents in s3://{S3_BUCKET}/{os.getenv('S3_PREFIX')}")
        print(f"  Sample files: {doc_count} (showing first 10)")

        # Count total documents
        paginator = s3_client.get_paginator('list_objects_v2')
        total = 0
        for page in paginator.paginate(Bucket=S3_BUCKET, Prefix=os.getenv('S3_PREFIX')):
            if 'Contents' in page:
                total += len([obj for obj in page['Contents']
                             if any(obj['Key'].endswith(ext) for ext in ['.txt', '.pdf', '.md'])])

        print(f"  Total documents: {total:,}")

        if total == 0:
            issues.append("No documents found in S3")
        elif total < 1000:
            print(f"  ⚠️  Only {total} documents (expected ~90,000)")
    else:
        print(f"❌ No documents found in S3 bucket")
        issues.append("S3 bucket empty or inaccessible")

except Exception as e:
    print(f"❌ S3 Connection FAILED: {e}")
    issues.append(f"Cannot connect to S3: {e}")

# Test 7: Verify index tracker
print("\n7️⃣  Testing Index Tracker...")
print("-"*80)

try:
    from index_tracker import IndexTracker

    tracker = IndexTracker()
    tracker_exists = tracker.download_tracker()

    if tracker_exists:
        stats = tracker.get_stats()
        print("✓ Tracker EXISTS in S3")
        print(f"  Total processed: {stats['total_processed']:,} files")
        print(f"  Success rate: {stats['success_rate']:.1f}%")
        print(f"  Last updated: {stats['last_updated']}")
    else:
        print("ℹ️  Tracker does not exist yet (will be created)")
        print("  This is normal for first-time indexing")

except Exception as e:
    print(f"⚠️  Tracker test failed: {e}")
    print("  Tracker will be created during indexing")

# Test 8: Syntax check both indexers
print("\n8️⃣  Testing Indexer Scripts Syntax...")
print("-"*80)

try:
    import py_compile

    py_compile.compile('simple_index_creator.py', doraise=True)
    print("✓ simple_index_creator.py: Valid syntax")

    py_compile.compile('incremental_indexer.py', doraise=True)
    print("✓ incremental_indexer.py: Valid syntax")

    py_compile.compile('index_tracker.py', doraise=True)
    print("✓ index_tracker.py: Valid syntax")

except SyntaxError as e:
    print(f"❌ Syntax error in {e.filename}: {e}")
    issues.append(f"Syntax error: {e}")

# Final summary
print("\n" + "="*80)
print("VERIFICATION SUMMARY")
print("="*80)

if issues:
    print("\n❌ CRITICAL ISSUES FOUND - DO NOT START INDEXING YET!\n")
    for i, issue in enumerate(issues, 1):
        print(f"{i}. {issue}")
    print("\nPlease fix these issues before running indexer.")
    print("\nNext steps:")
    print("  1. Fix the issues listed above")
    print("  2. Run this script again: python3 verify_fixes.py")
    print("  3. Once all tests pass, test with 100 docs first")
else:
    print("\n✅ ALL TESTS PASSED!")
    print("\n" + "="*80)
    print("SYSTEM IS READY FOR INDEXING")
    print("="*80)
    print("\nRecommended approach for 90K files:")
    print("\n📋 Phase 1: Small Test (100 documents)")
    print("  1. Edit .env: MAX_FILES_TO_PROCESS=100")
    print("  2. Run: python3 incremental_indexer.py")
    print("  3. Verify: python3 test_5_methods.py")
    print("  4. Check results look correct")
    print("\n📋 Phase 2: Medium Test (1,000 documents)")
    print("  1. Edit .env: MAX_FILES_TO_PROCESS=1000")
    print("  2. Run: python3 incremental_indexer.py")
    print("  3. Verify retrieval still works")
    print("  4. Check processing time (~14 minutes expected)")
    print("\n📋 Phase 3: Production Run (All 90K documents)")
    print("  1. Edit .env: MAX_FILES_TO_PROCESS=0")
    print("  2. Run in screen: screen -S indexing")
    print("  3. Run: python3 incremental_indexer.py")
    print("  4. Detach: Ctrl+A then D")
    print("  5. Monitor: tail -f indexing.log")
    print("\n⏱️  Estimated Time: ~21 hours for 90K documents")
    print("💰 Estimated Cost: ~$3,780 (one-time)")
    print("\n" + "="*80)

print("\n")
