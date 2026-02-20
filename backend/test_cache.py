#!/usr/bin/env python3
"""
Quick test to verify prompt caching is working with Nova Pro
"""

import boto3
import os
import json
from dotenv import load_dotenv

load_dotenv()

AWS_REGION = os.getenv('AWS_REGION', 'eu-north-1')
region_prefix = AWS_REGION.split('-')[0] if AWS_REGION else 'us'
NOVA_MODEL_ID = os.getenv('NOVA_MODEL_ID', f'{region_prefix}.amazon.nova-pro-v1:0')

print("=" * 80)
print("PROMPT CACHING TEST FOR NOVA PRO")
print("=" * 80)
print(f"\nModel ID: {NOVA_MODEL_ID}")
print(f"Region: {AWS_REGION}")

# Create Bedrock client
bedrock = boto3.client('bedrock-runtime', region_name=AWS_REGION)

# Create a document context with >1000 tokens
long_document = """
This is a long document about artificial intelligence and machine learning.
It contains information about neural networks, deep learning, natural language processing,
computer vision, and various AI applications in healthcare, finance, and autonomous vehicles.

The field of artificial intelligence has evolved significantly over the past few decades.
Starting from simple rule-based systems, we've progressed to complex neural networks
that can learn from vast amounts of data. Deep learning, a subset of machine learning,
uses multiple layers of artificial neurons to process information hierarchically.

Natural language processing (NLP) enables machines to understand and generate human language.
Modern NLP systems use transformer architectures like BERT, GPT, and T5 to achieve
state-of-the-art results on tasks like translation, summarization, and question answering.

Computer vision allows machines to interpret and understand visual information from the world.
Convolutional neural networks (CNNs) have revolutionized image recognition, object detection,
and image segmentation tasks. Applications range from medical imaging to autonomous driving.

In healthcare, AI assists in diagnosis, drug discovery, and personalized treatment plans.
Machine learning models can analyze medical images, predict patient outcomes, and identify
patterns in genomic data that would be impossible for humans to detect manually.

The financial industry uses AI for fraud detection, algorithmic trading, risk assessment,
and customer service automation. Natural language processing helps analyze market sentiment
from news articles and social media to inform trading decisions.

Autonomous vehicles rely on a combination of computer vision, sensor fusion, and reinforcement
learning to navigate safely. These systems must process real-time data from cameras, lidar,
radar, and GPS to make split-second decisions in complex traffic scenarios.

Ethical considerations in AI include bias in training data, transparency of decision-making,
privacy concerns, and the societal impact of automation. Responsible AI development requires
careful attention to fairness, accountability, and transparency.

The future of AI promises even more advanced systems with better reasoning capabilities,
improved transfer learning, and more efficient training methods. Ongoing research focuses
on areas like few-shot learning, multimodal AI, and explainable artificial intelligence.
""" * 3  # Repeat to ensure >1000 tokens

document_block = f"""<document>
{long_document}
</document>"""

print(f"\nDocument block size: ~{len(document_block) / 4:.0f} tokens (estimated)")

# Test 1: First call (should create cache)
print("\n" + "=" * 80)
print("TEST 1: First API Call (Cache Write)")
print("=" * 80)

chunk1 = "This is the first chunk of text that needs context."

chunk_instruction = f"""Here is the chunk we want to situate within the whole document:
<chunk>
{chunk1}
</chunk>

Please give a short succinct context to situate this chunk within the overall document for the purposes of improving search retrieval of the chunk. Answer only with the succinct context and nothing else."""

try:
    response1 = bedrock.converse(
        modelId=NOVA_MODEL_ID,
        messages=[
            {
                "role": "user",
                "content": [
                    {"text": document_block},  # This will be cached
                    {"cachePoint": {"type": "default"}},  # Cache checkpoint
                    {"text": chunk_instruction}  # Not cached
                ]
            }
        ],
        inferenceConfig={
            "maxTokens": 150,
            "temperature": 0.3
        }
    )

    usage1 = response1.get('usage', {})
    print(f"\n✓ API Call Successful")
    print(f"Response: {response1['output']['message']['content'][0]['text'][:100]}...")
    print(f"\nRaw usage object: {usage1}")
    print(f"\nUsage Metrics:")
    print(f"  Input Tokens:        {usage1.get('inputTokens', 0):,}")
    print(f"  Output Tokens:       {usage1.get('outputTokens', 0):,}")
    print(f"  Cache Write Tokens:  {usage1.get('cacheCreationInputTokens', usage1.get('CacheWriteInputTokens', 0)):,}")
    print(f"  Cache Read Tokens:   {usage1.get('cacheReadInputTokens', usage1.get('CacheReadInputTokens', 0)):,}")

    cache_write = usage1.get('cacheCreationInputTokens', usage1.get('CacheWriteInputTokens', 0))
    if cache_write > 0:
        print("\n✅ Cache was CREATED (first call working correctly)")
    else:
        print("\n❌ Cache was NOT created (document may be too short)")

except Exception as e:
    print(f"\n❌ Error: {e}")
    import traceback
    traceback.print_exc()
    exit(1)

# Test 2: Second call (should read from cache)
print("\n" + "=" * 80)
print("TEST 2: Second API Call (Cache Read)")
print("=" * 80)
print("Waiting 1 second before second call...")
import time
time.sleep(1)

chunk2 = "This is a different chunk that also needs context from the same document."

chunk_instruction2 = f"""Here is the chunk we want to situate within the whole document:
<chunk>
{chunk2}
</chunk>

Please give a short succinct context to situate this chunk within the overall document for the purposes of improving search retrieval of the chunk. Answer only with the succinct context and nothing else."""

try:
    response2 = bedrock.converse(
        modelId=NOVA_MODEL_ID,
        messages=[
            {
                "role": "user",
                "content": [
                    {"text": document_block},  # SAME document (should hit cache)
                    {"cachePoint": {"type": "default"}},
                    {"text": chunk_instruction2}  # Different instruction
                ]
            }
        ],
        inferenceConfig={
            "maxTokens": 150,
            "temperature": 0.3
        }
    )

    usage2 = response2.get('usage', {})
    print(f"\n✓ API Call Successful")
    print(f"Response: {response2['output']['message']['content'][0]['text'][:100]}...")
    print(f"\nRaw usage object: {usage2}")
    print(f"\nUsage Metrics:")
    print(f"  Input Tokens:        {usage2.get('inputTokens', 0):,}")
    print(f"  Output Tokens:       {usage2.get('outputTokens', 0):,}")
    print(f"  Cache Write Tokens:  {usage2.get('cacheCreationInputTokens', usage2.get('CacheWriteInputTokens', 0)):,}")
    print(f"  Cache Read Tokens:   {usage2.get('cacheReadInputTokens', usage2.get('CacheReadInputTokens', 0)):,}")

    cache_read = usage2.get('cacheReadInputTokens', usage2.get('CacheReadInputTokens', 0))
    if cache_read > 0:
        print("\n✅ Cache was READ (caching is working!)")

        # Calculate savings
        tokens_without_cache = usage1.get('inputTokens', 0)
        tokens_with_cache = usage2.get('inputTokens', 0)
        savings = ((tokens_without_cache - tokens_with_cache) / tokens_without_cache) * 100
        print(f"\n💰 Cost Savings:")
        print(f"  First call:  {usage1.get('inputTokens', 0):,} tokens")
        print(f"  Second call: {usage2.get('inputTokens', 0):,} tokens")
        print(f"  Savings:     {savings:.1f}%")
    else:
        print("\n❌ Cache was NOT read (caching is NOT working)")
        print("Possible reasons:")
        print("  - Document context changed between calls")
        print("  - Cache expired (5 minute TTL)")
        print("  - Document is below 1000 token minimum")

except Exception as e:
    print(f"\n❌ Error: {e}")
    import traceback
    traceback.print_exc()
    exit(1)

# Summary
print("\n" + "=" * 80)
print("SUMMARY")
print("=" * 80)

cache_write = usage1.get('cacheCreationInputTokens', usage1.get('CacheWriteInputTokens', 0))
cache_read = usage2.get('cacheReadInputTokens', usage2.get('CacheReadInputTokens', 0))

if cache_write > 0 and cache_read > 0:
    print("\n✅✅✅ PROMPT CACHING IS WORKING CORRECTLY ✅✅✅")
    print(f"\nCache created: {cache_write:,} tokens")
    print(f"Cache read:    {cache_read:,} tokens")
    print(f"\nThe incremental indexer should be using caching for all documents.")
elif cache_write > 0 and cache_read == 0:
    print("\n⚠️  CACHE CREATED BUT NOT READ")
    print("This could mean:")
    print("  - Cache hasn't had time to propagate (try again)")
    print("  - Document context changed between calls")
    print("  - Cache expired (within 5 min TTL)")
elif cache_write == 0:
    print("\n❌❌❌ PROMPT CACHING IS NOT WORKING ❌❌❌")
    print(f"\nDocument context: ~{len(document_block) / 4:.0f} tokens")
    print("Required minimum: 1000 tokens")
    print("\nThe document context may be too short.")

print("\n" + "=" * 80)
