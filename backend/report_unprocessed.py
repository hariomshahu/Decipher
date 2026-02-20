#!/usr/bin/env python3
"""
Report Unprocessed Documents
Generates a report of documents that haven't been processed yet
"""

import json
import os
import boto3
from dotenv import load_dotenv
from datetime import datetime

load_dotenv()

# Configuration
S3_BUCKET = os.getenv('S3_BUCKET')
S3_PREFIX = os.getenv('S3_PREFIX', '')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')
SUPPORTED_EXTENSIONS = ('.txt', '.pdf', '.md')

CHECKPOINT_DIR = 'checkpoints'
CHECKPOINT_FILE = f'{CHECKPOINT_DIR}/metadata_extraction_checkpoint.json'
REPORT_FILE = f'{CHECKPOINT_DIR}/unprocessed_documents.txt'
REPORT_JSON_FILE = f'{CHECKPOINT_DIR}/unprocessed_documents.json'

# Initialize client
s3_client = boto3.client('s3', region_name=AWS_REGION)


def load_checkpoint():
    """Load extraction checkpoint"""
    if os.path.exists(CHECKPOINT_FILE):
        try:
            with open(CHECKPOINT_FILE, 'r') as f:
                return json.load(f)
        except:
            pass
    return None


def list_all_documents():
    """List all documents in S3"""
    try:
        paginator = s3_client.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=S3_BUCKET, Prefix=S3_PREFIX)
        
        documents = []
        for page in pages:
            if 'Contents' in page:
                for obj in page['Contents']:
                    key = obj['Key']
                    # Skip metadata folder
                    if '/metadata/' in key:
                        continue
                    # Only process supported documents
                    if key.endswith(SUPPORTED_EXTENSIONS):
                        documents.append(key)
        
        return documents
    
    except Exception as e:
        print(f"Error listing documents: {e}")
        return []


def check_metadata_exists(s3_key):
    """Check if metadata file exists in S3"""
    try:
        filename = os.path.basename(s3_key)
        metadata_key = f"{S3_METADATA_PREFIX}{filename}.metadata.json"
        s3_client.head_object(Bucket=S3_BUCKET, Key=metadata_key)
        return True
    except:
        return False


def generate_report():
    """Generate unprocessed documents report"""
    print("="*80)
    print("📊 UNPROCESSED DOCUMENTS REPORT")
    print("="*80)
    
    # Load checkpoint
    checkpoint = load_checkpoint()
    
    # Get all documents
    print("\n🔍 Scanning S3 bucket...")
    all_documents = list_all_documents()
    
    if not all_documents:
        print("❌ No documents found in S3 bucket")
        return
    
    print(f"✓ Found {len(all_documents):,} total documents in S3")
    
    # Determine processed documents
    processed_from_checkpoint = set()
    if checkpoint:
        processed_from_checkpoint = set(checkpoint.get('processed', []))
        print(f"✓ Found checkpoint with {len(processed_from_checkpoint):,} processed documents")
    else:
        print("⚠️  No checkpoint found - checking S3 metadata files instead")
    
    # Find unprocessed documents
    print("\n🔍 Checking processing status...")
    
    unprocessed = []
    processed_count = 0
    
    for doc in all_documents:
        # Check both checkpoint and S3 metadata
        in_checkpoint = doc in processed_from_checkpoint
        has_metadata = check_metadata_exists(doc)
        
        if in_checkpoint or has_metadata:
            processed_count += 1
        else:
            unprocessed.append(doc)
    
    # Generate report
    print("\n" + "="*80)
    print("📈 SUMMARY")
    print("="*80)
    print(f"\nTotal Documents:     {len(all_documents):,}")
    print(f"Processed:           {processed_count:,} ({processed_count/len(all_documents)*100:.1f}%)")
    print(f"Unprocessed:         {len(unprocessed):,} ({len(unprocessed)/len(all_documents)*100:.1f}%)")
    
    if checkpoint:
        stats = checkpoint.get('stats', {})
        print(f"\nFailed:              {stats.get('failed', 0):,}")
        print(f"Skipped:             {stats.get('skipped', 0):,}")
    
    # Save reports
    if unprocessed:
        print("\n📄 UNPROCESSED DOCUMENTS:")
        print("="*80)
        
        # Save to text file
        try:
            with open(REPORT_FILE, 'w') as f:
                f.write(f"Unprocessed Documents Report\n")
                f.write(f"Generated: {datetime.now().isoformat()}\n")
                f.write(f"Total: {len(unprocessed):,}\n")
                f.write("="*80 + "\n\n")
                
                for i, doc in enumerate(unprocessed, 1):
                    f.write(f"{i}. {doc}\n")
            
            print(f"✓ Text report saved: {REPORT_FILE}")
        except Exception as e:
            print(f"⚠️  Could not save text report: {e}")
        
        # Save to JSON
        try:
            report_data = {
                'generated_at': datetime.now().isoformat(),
                'total_documents': len(all_documents),
                'processed': processed_count,
                'unprocessed_count': len(unprocessed),
                'unprocessed_documents': unprocessed
            }
            
            with open(REPORT_JSON_FILE, 'w') as f:
                json.dump(report_data, f, indent=2)
            
            print(f"✓ JSON report saved: {REPORT_JSON_FILE}")
        except Exception as e:
            print(f"⚠️  Could not save JSON report: {e}")
        
        # Show first 20
        print(f"\nFirst 20 unprocessed documents:")
        for i, doc in enumerate(unprocessed[:20], 1):
            print(f"  {i}. {doc}")
        
        if len(unprocessed) > 20:
            print(f"  ... and {len(unprocessed) - 20:,} more")
        
        print(f"\n💡 Full list saved to: {REPORT_FILE}")
        
    else:
        print("\n✅ All documents have been processed!")
        print("No unprocessed documents found.")
    
    print("\n" + "="*80)
    
    # Instructions
    if unprocessed:
        print("\n🚀 TO PROCESS REMAINING DOCUMENTS:")
        print("="*80)
        print("\nSimply run the extractor again:")
        print("  python simple_metadata_extractor_scale.py --workers 5")
        print("\nThe script will automatically:")
        print("  • Skip already-processed documents")
        print("  • Process only the remaining documents")
        print("  • Update the checkpoint as it goes")
        print("\nOr process specific batch:")
        print(f"  python simple_metadata_extractor_scale.py --max-files {min(1000, len(unprocessed))}")
        print("="*80)


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Report Unprocessed Documents')
    parser.add_argument('--detailed', action='store_true', help='Show detailed status for each document')
    
    args = parser.parse_args()
    
    generate_report()


if __name__ == "__main__":
    main()



