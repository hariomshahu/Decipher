#!/usr/bin/env python3
"""
Test script for Contextual Retrieval implementation

This script demonstrates the difference between:
1. Basic chunking (old approach)
2. Contextual Retrieval (Anthropic's approach)

Usage:
    python test_contextual_retrieval.py
"""

import os
from dotenv import load_dotenv
from groq import Groq
import json

load_dotenv()

# Sample document for testing
SAMPLE_DOCUMENT = """
Kenya Agriculture Modernization Project - Final Evaluation Report

Executive Summary:
The Kenya Agriculture Modernization Project (KAMP) was a five-year initiative
funded by USAID to improve agricultural productivity and food security among
smallholder farmers in rural Kenya. The project operated in three counties:
Kisumu, Kakamega, and Bungoma.

Training Program Results:
The program trained 500 smallholder farmers in modern irrigation techniques,
resulting in a 40% increase in crop yields. Participants received drip irrigation
equipment and attended 12 weekly workshops on water management. Follow-up surveys
showed 85% of trained farmers continued using these techniques after project completion.

Women's Empowerment Component:
A special focus on women farmers led to the formation of 15 women-led agricultural
cooperatives. These cooperatives received business training and micro-loans to
purchase farming equipment. Women's income increased by an average of 60% in the
first year, with significant improvements in household food security.

Market Linkages:
The project established connections between farmers and urban markets in Nairobi
and Mombasa. A mobile app was developed to provide real-time market prices and
connect buyers with sellers. This reduced post-harvest losses by 30% and increased
farmer profits by 25%.

Sustainability and Lessons Learned:
Key sustainability measures included training local agricultural extension officers
and establishing farmer-to-farmer knowledge transfer programs. The main challenge
was initial resistance to new techniques, overcome through demonstration plots and
peer learning. Future projects should allocate more resources to change management
and community engagement from the outset.
"""

SAMPLE_METADATA = {
    "title": "Kenya Agriculture Modernization Project - Final Evaluation Report",
    "region": "Sub-Saharan Africa",
    "country": ["Kenya"],
    "sectors": ["Agriculture & Food Security", "Economic Growth & Trade"],
    "target_beneficiaries": ["Farmers", "Women", "Rural Communities"],
    "fiscal_year": ["FY2019", "FY2020"],
    "summary": "Evaluation of a five-year agricultural modernization project in Kenya focusing on irrigation, women's empowerment, and market linkages."
}


def chunk_text_simple(text: str, chunk_size: int = 100) -> list:
    """Simple chunking by words"""
    words = text.split()
    chunks = []
    for i in range(0, len(words), chunk_size):
        chunk = ' '.join(words[i:i + chunk_size])
        chunks.append(chunk)
    return chunks


def generate_chunk_context(chunk: str, full_document: str, metadata: dict, chunk_index: int, total_chunks: int) -> str:
    """Generate contextual information for a chunk"""
    groq_client = Groq(api_key=os.getenv('GROQ_API_KEY'))

    doc_context = full_document[:2000]  # First 2000 chars

    prompt = f"""<document>
{doc_context}
</document>

Document Metadata:
- Title: {metadata.get('title', 'Unknown')}
- Region: {metadata.get('region', 'Unknown')}
- Country: {metadata.get('country', 'Unknown')}
- Sectors: {metadata.get('sectors', [])}
- Target Beneficiaries: {metadata.get('target_beneficiaries', [])}

This document has been divided into {total_chunks} chunks. You are analyzing chunk {chunk_index + 1}/{total_chunks}.

<chunk>
{chunk[:300]}
</chunk>

Please provide a concise context (2-3 sentences, max 100 words) that situates this chunk within the whole document.
The context should:
1. Explain what this chunk discusses
2. Relate it to the document's main topic/purpose
3. Help distinguish it from other parts of the document

Provide ONLY the contextual summary, no additional commentary."""

    response = groq_client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {
                "role": "system",
                "content": "You are a helpful assistant that generates concise contextual summaries for document chunks to improve semantic search retrieval."
            },
            {
                "role": "user",
                "content": prompt
            }
        ],
        temperature=0.3,
        max_tokens=150
    )

    return response.choices[0].message.content.strip()


def demonstrate_contextual_retrieval():
    """Demonstrate the difference between basic and contextual chunking"""

    print("="*80)
    print("=== Contextual Retrieval Demonstration ===")
    print("="*80)
    print("\nSample Document:")
    print("-"*80)
    print(SAMPLE_DOCUMENT[:500] + "...")
    print("-"*80)

    # Chunk the document
    chunks = chunk_text_simple(SAMPLE_DOCUMENT, chunk_size=60)
    print(f"\n✓ Document split into {len(chunks)} chunks (60 words each)")

    # Process each chunk
    print("\n" + "="*80)
    print("=== Chunk Analysis ===")
    print("="*80)

    for i, chunk in enumerate(chunks[:3]):  # Show first 3 chunks
        print(f"\n{'='*80}")
        print(f"CHUNK {i+1}/{len(chunks)}")
        print(f"{'='*80}")

        print(f"\n📄 Original Chunk:")
        print(f"{'-'*80}")
        print(chunk)
        print(f"{'-'*80}")

        print(f"\n🎯 Generating Contextual Information...")
        try:
            context = generate_chunk_context(
                chunk=chunk,
                full_document=SAMPLE_DOCUMENT,
                metadata=SAMPLE_METADATA,
                chunk_index=i,
                total_chunks=len(chunks)
            )

            print(f"\n✓ Generated Context:")
            print(f"{'-'*80}")
            print(context)
            print(f"{'-'*80}")

            print(f"\n📊 Final Embedded Text (Context + Chunk):")
            print(f"{'-'*80}")
            final_text = f"{context}\n\n{chunk}"
            print(final_text)
            print(f"{'-'*80}")

            print(f"\n✨ Benefits:")
            print(f"  • Added semantic context about chunk's role in document")
            print(f"  • Improved disambiguation from other chunks")
            print(f"  • Richer embedding for better retrieval")

        except Exception as e:
            print(f"\n❌ Error generating context: {e}")
            print(f"   Make sure GROQ_API_KEY is set in .env")

    print("\n" + "="*80)
    print("=== Summary ===")
    print("="*80)
    print("\n✅ Contextual Retrieval adds:")
    print("  1. Document-level context to each chunk")
    print("  2. Explanation of chunk's purpose and position")
    print("  3. Distinction from other chunks")
    print("\n✅ This improves:")
    print("  • Semantic search accuracy")
    print("  • Relevance ranking")
    print("  • Disambiguation of similar chunks")
    print("\n✅ Cost:")
    print(f"  • ~{len(chunks)} LLM calls per document")
    print(f"  • ~150 tokens per chunk = ~{len(chunks) * 150} tokens total")
    print(f"  • Estimated cost: ~$0.002 per document (using Groq)")
    print("\n" + "="*80)


def compare_with_basic_context():
    """Compare contextual retrieval with basic context headers"""

    print("\n" + "="*80)
    print("=== Comparison: Basic vs Contextual ===")
    print("="*80)

    chunks = chunk_text_simple(SAMPLE_DOCUMENT, chunk_size=60)
    sample_chunk = chunks[1]  # Second chunk (Training Program Results)

    print("\n📄 Original Chunk:")
    print("-"*80)
    print(sample_chunk)
    print("-"*80)

    # Basic context (old approach)
    print("\n1️⃣  BASIC CONTEXT HEADERS (Old Approach):")
    print("-"*80)
    basic_context = f"""Document: {SAMPLE_METADATA['title']}
Country: {SAMPLE_METADATA['country']}
Region: {SAMPLE_METADATA['region']}

{sample_chunk}"""
    print(basic_context)
    print("-"*80)

    # Contextual retrieval (new approach)
    print("\n2️⃣  CONTEXTUAL RETRIEVAL (Anthropic's Approach):")
    print("-"*80)
    try:
        context = generate_chunk_context(
            chunk=sample_chunk,
            full_document=SAMPLE_DOCUMENT,
            metadata=SAMPLE_METADATA,
            chunk_index=1,
            total_chunks=len(chunks)
        )
        contextual = f"{context}\n\n{sample_chunk}"
        print(contextual)
        print("-"*80)

        print("\n📊 Key Differences:")
        print("  Basic Context:")
        print("    • Just metadata fields")
        print("    • Generic, same for all chunks")
        print("    • No explanation of chunk's purpose")
        print("\n  Contextual Retrieval:")
        print("    • Explains what chunk discusses")
        print("    • Relates to document's main topic")
        print("    • Distinguishes from other chunks")
        print("    • Provides semantic context")

    except Exception as e:
        print(f"Error: {e}")

    print("\n" + "="*80)


def test_metadata_structure():
    """Show the metadata structure with contextual retrieval"""

    print("\n" + "="*80)
    print("=== Metadata Structure ===")
    print("="*80)

    chunks = chunk_text_simple(SAMPLE_DOCUMENT, chunk_size=60)
    sample_chunk = chunks[1]

    try:
        context = generate_chunk_context(
            chunk=sample_chunk,
            full_document=SAMPLE_DOCUMENT,
            metadata=SAMPLE_METADATA,
            chunk_index=1,
            total_chunks=len(chunks)
        )

        # Simulate Pinecone metadata structure
        pinecone_vector = {
            "id": "docs_kenya_ag_report_chunk_1",
            "values": "[1024-dimensional embedding would go here]",
            "metadata": {
                "s3_key": "docs/kenya_ag_report.txt",

                # Chunk content
                "chunk_text": sample_chunk[:500],
                "chunk_context": context[:500],
                "has_context": True,

                # Position info
                "chunk_index": 1,
                "total_chunks": len(chunks),

                # Document metadata
                "title": SAMPLE_METADATA["title"][:500],
                "region": SAMPLE_METADATA["region"],
                "country": SAMPLE_METADATA["country"][:5],
                "sectors": SAMPLE_METADATA["sectors"][:5],
                "target_beneficiaries": SAMPLE_METADATA["target_beneficiaries"][:5],
                "fiscal_year": SAMPLE_METADATA["fiscal_year"][:5],
            }
        }

        print("\nPinecone Vector Structure:")
        print("-"*80)
        print(json.dumps(pinecone_vector, indent=2))
        print("-"*80)

        print("\n✅ Key Metadata Fields:")
        print("  • chunk_text: Original chunk for display")
        print("  • chunk_context: Generated contextual summary")
        print("  • has_context: Boolean flag")
        print("  • All filtering metadata preserved (region, country, etc.)")

    except Exception as e:
        print(f"Error: {e}")

    print("\n" + "="*80)


def main():
    """Run all demonstrations"""

    # Check API key
    if not os.getenv('GROQ_API_KEY'):
        print("❌ Error: GROQ_API_KEY not found in .env file")
        print("Please add your Groq API key to the .env file:")
        print("GROQ_API_KEY=your_api_key_here")
        return

    print("\n" + "🎯"*40)
    print("CONTEXTUAL RETRIEVAL DEMONSTRATION")
    print("Following Anthropic's approach")
    print("🎯"*40 + "\n")

    # Run demonstrations
    demonstrate_contextual_retrieval()
    compare_with_basic_context()
    test_metadata_structure()

    print("\n" + "="*80)
    print("=== Next Steps ===")
    print("="*80)
    print("\n1. Review the generated contexts above")
    print("2. Run the full pipeline: python simple_index_creator.py")
    print("3. Test retrieval quality with contextual embeddings")
    print("4. Compare with basic approach (set CONTEXTUAL_RETRIEVAL_ENABLED=false)")
    print("\n" + "="*80)
    print("\n✨ Contextual Retrieval implementation complete!")
    print("   Ready to improve your RAG system's accuracy by up to 67%")
    print("="*80 + "\n")


if __name__ == "__main__":
    main()
