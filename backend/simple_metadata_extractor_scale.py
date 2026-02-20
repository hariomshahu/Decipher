#!/usr/bin/env python3
"""
Enhanced Metadata Extractor for Large Scale (100K+ documents)
Features:
- Exponential retry with backoff
- Checkpointing/resume capability
- Adaptive rate limiting
- Parallel processing (configurable workers)
- Progress logging
- Cost tracking
- Failed documents report
"""

import boto3
import json
import os
import time
import re
from groq import Groq
from typing import List, Dict, Optional
from tqdm import tqdm
from dotenv import load_dotenv
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
from pathlib import Path

load_dotenv()

# Configuration
S3_BUCKET = os.getenv('S3_BUCKET')
S3_PREFIX = os.getenv('S3_PREFIX', '')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')
GROQ_API_KEY = os.getenv('GROQ_API_KEY')
GROQ_MODEL = os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')
MAX_FILES = int(os.getenv('MAX_FILES', 0))

# Checkpoint configuration
CHECKPOINT_DIR = 'checkpoints'
CHECKPOINT_FILE = f'{CHECKPOINT_DIR}/metadata_extraction_checkpoint.json'
FAILED_DOCS_FILE = f'{CHECKPOINT_DIR}/failed_documents.json'
PROGRESS_LOG_FILE = f'{CHECKPOINT_DIR}/progress_log.txt'

# Cost tracking (Groq llama-3.3-70b-versatile)
COST_PER_MILLION_INPUT_TOKENS = 0.59
COST_PER_MILLION_OUTPUT_TOKENS = 0.79

# Supported file extensions
SUPPORTED_EXTENSIONS = ('.txt', '.pdf', '.md')

# Initialize clients
s3_client = boto3.client('s3', region_name=AWS_REGION)
groq_client = Groq(api_key=GROQ_API_KEY)

# Extraction prompt (same as original)
METADATA_EXTRACTION_PROMPT = """You are a USAID document metadata extraction expert. Extract ONLY the following 9 essential fields from the document.

CRITICAL: Extract exactly what you see. Do NOT standardize values - we will map them later.

Extract these fields:

1. **title**: Full document title (string)

2. **region**: PRIMARY geographic region mentioned (SINGLE VALUE, not array)
   Examples: "Sub-Saharan Africa", "East Africa", "Southern Africa", "Asia", "Latin America", etc.
   If multiple regions, pick the MOST PROMINENT ONE.

3. **country**: List of ALL countries mentioned in the document (ARRAY)
   Examples: ["Kenya"], ["Brazil", "Peru"], ["Democratic Republic of Congo", "Tanzania"], etc.
   Include all countries discussed, not just the primary one.

4. **summary**: A comprehensive and detailed summary (200-500 words) that captures:
   - What the document is about
   - Key findings, results, and main points
   - Geographic and sector context
   - Target beneficiaries or populations
   - Project objectives and outcomes
   - Recommendations if available
   Make this RICH and DESCRIPTIVE - this is the primary text for metadata index embedding!

5. **keywords**: Extract 20-30 relevant keywords that capture:
   - Technical terms
   - Sector-specific terminology
   - Geographic identifiers
   - Program names
   - Development concepts

6. **fiscal_year**: List of ALL fiscal years mentioned (ARRAY, can have multiple values)
   Examples: ["FY2024"], ["FY 2023", "FY 2024"], ["Fiscal Year 2022"], ["2024"], ["1987", "1988"], etc.
   Include all fiscal years discussed in the document, not just the primary one.

7. **document_date**: Publication or release date of the document (SINGLE VALUE)
   Examples: "1997", "March 2024", "2023-05-15", "May 1987", "1995-12", etc.
   Extract the date when the document was published/released/issued.
   Look for: "Published:", "Release Date:", "Date:", "Issued:", dates in headers/footers, etc.
   If no explicit date found, use null.

8. **sectors**: List of development sectors (extract EXACTLY as written)
   Examples: ["Agriculture", "Health", "Education", "Water and Sanitation", "Governance", etc.]

9. **target_beneficiaries**: List of target beneficiary groups (extract as written)
   Examples: ["Women", "Youth", "Farmers", "Small businesses", "Rural communities", etc.]

Return ONLY valid JSON. Use null for missing fields, empty arrays [] for missing lists.

**IMPORTANT**: Make the summary RICH and DETAILED (100-200 words) - it will be used for semantic search!

Document text:
{document_text}

Return only the JSON object with these 9 fields."""


class CheckpointManager:
    """Manages checkpointing for resume capability"""
    
    def __init__(self, checkpoint_file: str):
        self.checkpoint_file = checkpoint_file
        self.lock = threading.Lock()
        Path(CHECKPOINT_DIR).mkdir(exist_ok=True)
        
        # Load existing checkpoint
        self.checkpoint = self._load_checkpoint()
    
    def _load_checkpoint(self) -> Dict:
        """Load checkpoint from disk"""
        if os.path.exists(self.checkpoint_file):
            try:
                with open(self.checkpoint_file, 'r') as f:
                    return json.load(f)
            except:
                pass
        
        return {
            'processed': [],
            'failed': [],
            'start_time': datetime.now().isoformat(),
            'last_update': datetime.now().isoformat(),
            'stats': {
                'processed': 0,
                'skipped': 0,
                'failed': 0,
                'total_input_tokens': 0,
                'total_output_tokens': 0,
                'total_cost': 0.0
            }
        }
    
    def save_checkpoint(self):
        """Save checkpoint to disk"""
        with self.lock:
            self.checkpoint['last_update'] = datetime.now().isoformat()
            try:
                with open(self.checkpoint_file, 'w') as f:
                    json.dump(self.checkpoint, f, indent=2)
            except Exception as e:
                print(f"Warning: Failed to save checkpoint: {e}")
    
    def is_processed(self, s3_key: str) -> bool:
        """Check if document is already processed"""
        return s3_key in self.checkpoint['processed']
    
    def mark_processed(self, s3_key: str):
        """Mark document as processed"""
        with self.lock:
            if s3_key not in self.checkpoint['processed']:
                self.checkpoint['processed'].append(s3_key)
            self.checkpoint['stats']['processed'] += 1
    
    def mark_failed(self, s3_key: str, error: str):
        """Mark document as failed"""
        with self.lock:
            self.checkpoint['failed'].append({
                's3_key': s3_key,
                'error': error,
                'timestamp': datetime.now().isoformat()
            })
            self.checkpoint['stats']['failed'] += 1
    
    def mark_skipped(self):
        """Increment skipped counter"""
        with self.lock:
            self.checkpoint['stats']['skipped'] += 1
    
    def update_token_usage(self, input_tokens: int, output_tokens: int):
        """Update token usage and cost"""
        with self.lock:
            self.checkpoint['stats']['total_input_tokens'] += input_tokens
            self.checkpoint['stats']['total_output_tokens'] += output_tokens
            
            # Calculate cost
            input_cost = (input_tokens / 1_000_000) * COST_PER_MILLION_INPUT_TOKENS
            output_cost = (output_tokens / 1_000_000) * COST_PER_MILLION_OUTPUT_TOKENS
            self.checkpoint['stats']['total_cost'] += (input_cost + output_cost)
    
    def get_stats(self) -> Dict:
        """Get current statistics"""
        return self.checkpoint['stats'].copy()
    
    def save_failed_documents_report(self):
        """Save failed documents to separate file"""
        if self.checkpoint['failed']:
            try:
                with open(FAILED_DOCS_FILE, 'w') as f:
                    json.dump(self.checkpoint['failed'], f, indent=2)
                print(f"\n📄 Failed documents report saved: {FAILED_DOCS_FILE}")
            except Exception as e:
                print(f"Warning: Failed to save failed documents report: {e}")


class ScalableMetadataExtractor:
    """Enhanced metadata extractor for large-scale processing"""
    
    def __init__(self, max_workers: int = 5, checkpoint_interval: int = 10):
        self.s3_client = s3_client
        self.groq_client = groq_client
        self.max_workers = max_workers
        self.checkpoint_interval = checkpoint_interval
        self.checkpoint_manager = CheckpointManager(CHECKPOINT_FILE)
        self.rate_limit_lock = threading.Lock()
        self.last_request_time = 0
        self.min_request_interval = 0.5  # Start with 0.5s between requests
        
    def list_documents(self) -> List[str]:
        """List all documents in S3 bucket"""
        try:
            paginator = self.s3_client.get_paginator('list_objects_v2')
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
    
    def download_document(self, s3_key: str) -> Optional[str]:
        """Download document from S3 with retry"""
        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = self.s3_client.get_object(Bucket=S3_BUCKET, Key=s3_key)
                content = response['Body'].read()
                try:
                    return content.decode('utf-8')
                except UnicodeDecodeError:
                    return content.decode('latin-1', errors='ignore')
            
            except Exception as e:
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)  # Exponential backoff
                    continue
                print(f"  ❌ Error downloading {s3_key}: {e}")
                return None
        
        return None
    
    def adaptive_rate_limit(self):
        """Adaptive rate limiting"""
        with self.rate_limit_lock:
            now = time.time()
            time_since_last = now - self.last_request_time
            
            if time_since_last < self.min_request_interval:
                sleep_time = self.min_request_interval - time_since_last
                time.sleep(sleep_time)
            
            self.last_request_time = time.time()
    
    def extract_metadata_with_groq(self, document_text: str, s3_key: str) -> Optional[Dict]:
        """Extract metadata with exponential retry"""
        # Truncate document if too long
        if len(document_text) > 12000:
            document_text = document_text[:12000] + "\n\n[Document truncated for processing]"
        
        # Create prompt
        prompt = METADATA_EXTRACTION_PROMPT.format(document_text=document_text)
        
        max_retries = 5
        for attempt in range(max_retries):
            try:
                # Adaptive rate limiting
                self.adaptive_rate_limit()
                
                # Call Groq API
                response = self.groq_client.chat.completions.create(
                    model=GROQ_MODEL,
                    messages=[
                        {
                            "role": "system",
                            "content": "You are a metadata extraction expert. Return only valid JSON with the exact fields requested."
                        },
                        {
                            "role": "user",
                            "content": prompt
                        }
                    ],
                    temperature=0.1,
                    max_tokens=2500,
                    response_format={"type": "json_object"}
                )
                
                # Track token usage
                if hasattr(response, 'usage'):
                    self.checkpoint_manager.update_token_usage(
                        response.usage.prompt_tokens,
                        response.usage.completion_tokens
                    )
                
                # Parse response
                response_text = response.choices[0].message.content.strip()
                
                # Extract JSON if wrapped
                if '```json' in response_text:
                    response_text = response_text.split('```json')[1].split('```')[0].strip()
                elif '```' in response_text:
                    response_text = response_text.split('```')[1].split('```')[0].strip()
                
                metadata = json.loads(response_text)
                metadata['s3_key'] = s3_key
                
                return metadata
            
            except json.JSONDecodeError as e:
                if attempt < max_retries - 1:
                    print(f"  ⚠️  JSON parse error (attempt {attempt+1}/{max_retries}), retrying...")
                    time.sleep(2 ** attempt)
                    continue
                return None
            
            except Exception as e:
                error_str = str(e).lower()
                
                # Handle rate limit errors
                if 'rate' in error_str or '429' in error_str:
                    wait_time = min(60, (2 ** attempt) * 2)
                    print(f"  ⚠️  Rate limit hit, waiting {wait_time}s...")
                    time.sleep(wait_time)
                    # Increase min interval
                    with self.rate_limit_lock:
                        self.min_request_interval = min(2.0, self.min_request_interval * 1.5)
                    continue
                
                # Handle other errors
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt
                    print(f"  ⚠️  Error (attempt {attempt+1}/{max_retries}): {e}, retrying in {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                
                return None
        
        return None
    
    def validate_and_clean_metadata(self, metadata: Dict, document_text: str, s3_key: str) -> Dict:
        """Validate and clean extracted metadata (same as original)"""
        cleaned = {}
        
        # 1. Title
        cleaned['title'] = str(metadata.get('title', os.path.basename(s3_key)))[:500]
        
        # 2. Region
        region = metadata.get('region')
        if isinstance(region, list):
            region = region[0] if region else None
        if region and str(region).strip() and str(region).lower() not in ['none', 'null', 'unknown', '']:
            cleaned['region'] = str(region).strip()
        else:
            cleaned['region'] = 'unknown'
        
        # 3. Country (array)
        countries = metadata.get('country', [])
        if isinstance(countries, list):
            cleaned_countries = []
            for c in countries:
                if c and str(c).strip() and str(c).lower() not in ['none', 'null', 'unknown', '']:
                    cleaned_countries.append(str(c).strip())
            cleaned['country'] = cleaned_countries if cleaned_countries else ['unknown']
        elif countries:
            cleaned['country'] = [str(countries).strip()]
        else:
            cleaned['country'] = ['unknown']
        
        # 4. Summary
        summary = metadata.get('summary', '')
        if summary and len(str(summary).strip()) > 50:
            cleaned['summary'] = str(summary).strip()[:5000]
        else:
            first_paras = document_text[:2000].strip()
            cleaned['summary'] = f"{cleaned['title']}. {first_paras}"[:5000]
        
        # 5. Keywords
        keywords = metadata.get('keywords', [])
        if isinstance(keywords, list):
            cleaned['keywords'] = [str(k).strip() for k in keywords if k and str(k).strip()][:30]
        else:
            cleaned['keywords'] = []
        
        if len(cleaned['keywords']) < 5:
            text = f"{cleaned['title']} {cleaned['summary']}"
            words = re.findall(r'\b[A-Za-z]{5,}\b', text)
            additional_keywords = list(set(words))[:15]
            cleaned['keywords'].extend(additional_keywords)
            cleaned['keywords'] = list(set(cleaned['keywords']))[:30]
        
        # 6. Fiscal Year (ARRAY)
        fiscal_year = metadata.get('fiscal_year')
        # Ensure fiscal_year is an array
        if not isinstance(fiscal_year, list):
            fiscal_year = [fiscal_year] if fiscal_year else []
        # Clean and filter
        fiscal_year = [str(fy).strip() for fy in fiscal_year if fy and str(fy).strip()]
        if fiscal_year:
            cleaned['fiscal_year'] = fiscal_year
        else:
            # Try to extract from document text
            fy_matches = re.findall(r'FY\s?(\d{2,4})', document_text[:5000], re.IGNORECASE)
            if fy_matches:
                # Take up to 3 unique matches
                cleaned['fiscal_year'] = list(set([f"FY{match}" for match in fy_matches]))[:3]
            else:
                cleaned['fiscal_year'] = ['unknown']
        
        # 7. Document Date
        document_date = metadata.get('document_date')
        if isinstance(document_date, list):
            document_date = document_date[0] if document_date else None
        if document_date and str(document_date).strip() and str(document_date).lower() not in ['none', 'null', 'unknown', '']:
            cleaned['document_date'] = str(document_date).strip()[:50]
        else:
            date_match = re.search(r'(?:Date|Published|Released|Issued):\s*([A-Za-z]+ \d{1,2},? \d{4}|\d{4}-\d{2}-\d{2}|\d{4})', 
                                 document_text[:5000], re.IGNORECASE)
            if date_match:
                cleaned['document_date'] = date_match.group(1).strip()
            else:
                cleaned['document_date'] = 'unknown'
        
        # 8. Sectors
        sectors = metadata.get('sectors', [])
        if isinstance(sectors, list):
            cleaned['sectors'] = [str(s).strip() for s in sectors if s and str(s).strip()][:10]
        else:
            cleaned['sectors'] = []
        if not cleaned['sectors']:
            cleaned['sectors'] = ['unknown']
        
        # 9. Target Beneficiaries
        beneficiaries = metadata.get('target_beneficiaries', [])
        if isinstance(beneficiaries, list):
            cleaned['target_beneficiaries'] = [str(b).strip() for b in beneficiaries if b and str(b).strip()][:10]
        else:
            cleaned['target_beneficiaries'] = []
        if not cleaned['target_beneficiaries']:
            cleaned['target_beneficiaries'] = ['unknown']
        
        # Add source
        cleaned['s3_key'] = s3_key
        
        return cleaned
    
    def save_metadata(self, metadata: Dict, s3_key: str) -> bool:
        """Save metadata to S3 with retry"""
        filename = os.path.basename(s3_key)
        metadata_key = f"{S3_METADATA_PREFIX}{filename}.metadata.json"
        
        max_retries = 3
        for attempt in range(max_retries):
            try:
                self.s3_client.put_object(
                    Bucket=S3_BUCKET,
                    Key=metadata_key,
                    Body=json.dumps(metadata, indent=2, ensure_ascii=False),
                    ContentType='application/json'
                )
                return True
            
            except Exception as e:
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)
                    continue
                print(f"  ❌ Error saving metadata: {e}")
                return False
        
        return False
    
    def metadata_exists(self, s3_key: str) -> bool:
        """Check if metadata already exists"""
        try:
            filename = os.path.basename(s3_key)
            metadata_key = f"{S3_METADATA_PREFIX}{filename}.metadata.json"
            self.s3_client.head_object(Bucket=S3_BUCKET, Key=metadata_key)
            return True
        except:
            return False
    
    def process_document(self, s3_key: str, reprocess: bool = False) -> bool:
        """Process a single document"""
        # Check checkpoint and metadata existence (skip if not reprocessing)
        if not reprocess:
            # Check checkpoint
            if self.checkpoint_manager.is_processed(s3_key):
                self.checkpoint_manager.mark_skipped()
                return True
            
            # Check if metadata exists in S3
            if self.metadata_exists(s3_key):
                self.checkpoint_manager.mark_processed(s3_key)
                self.checkpoint_manager.mark_skipped()
                return True
        
        # Download document
        document_text = self.download_document(s3_key)
        if not document_text or len(document_text.strip()) < 100:
            error = "Document too short or empty"
            self.checkpoint_manager.mark_failed(s3_key, error)
            return False
        
        # Extract metadata
        metadata = self.extract_metadata_with_groq(document_text, s3_key)
        if not metadata:
            error = "Metadata extraction failed"
            self.checkpoint_manager.mark_failed(s3_key, error)
            return False
        
        # Validate and clean
        cleaned_metadata = self.validate_and_clean_metadata(metadata, document_text, s3_key)
        
        # Save to S3
        if self.save_metadata(cleaned_metadata, s3_key):
            self.checkpoint_manager.mark_processed(s3_key)
            return True
        else:
            error = "Failed to save metadata"
            self.checkpoint_manager.mark_failed(s3_key, error)
            return False
    
    def log_progress(self, total: int):
        """Log progress to file"""
        stats = self.checkpoint_manager.get_stats()
        processed = stats['processed']
        
        if processed > 0 and processed % 100 == 0:
            elapsed_time = (datetime.now() - datetime.fromisoformat(self.checkpoint_manager.checkpoint['start_time'])).total_seconds()
            rate = processed / elapsed_time if elapsed_time > 0 else 0
            remaining = total - processed
            eta_seconds = remaining / rate if rate > 0 else 0
            eta_hours = eta_seconds / 3600
            
            log_entry = f"""
{datetime.now().isoformat()} - Progress Update
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Processed: {processed}/{total} ({processed/total*100:.1f}%)
Skipped: {stats['skipped']}
Failed: {stats['failed']}
Rate: {rate*3600:.0f} docs/hour
ETA: {eta_hours:.1f} hours
Cost so far: ${stats['total_cost']:.2f}
Tokens: {stats['total_input_tokens']:,} input, {stats['total_output_tokens']:,} output
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
            
            try:
                with open(PROGRESS_LOG_FILE, 'a') as f:
                    f.write(log_entry)
            except:
                pass
    
    def process_all_documents(self, max_files: int = 0, reprocess_all: bool = False):
        """Process all documents with parallel processing"""
        documents = self.list_documents()
        
        if not documents:
            print("No documents found")
            return
        
        print(f"✓ Found {len(documents)} documents")
        
        # Filter already processed if not reprocessing
        if not reprocess_all:
            unprocessed = [d for d in documents if not self.checkpoint_manager.is_processed(d)]
            print(f"✓ {len(unprocessed)} documents remaining to process")
            documents = unprocessed
        
        if max_files > 0 and max_files < len(documents):
            documents = documents[:max_files]
            print(f"Processing first {max_files} documents\n")
        
        total_docs = len(documents)
        if total_docs == 0:
            print("All documents already processed!")
            return
        
        print(f"\n🚀 Starting parallel processing with {self.max_workers} workers")
        print(f"📊 Progress updates every 100 documents")
        print(f"💾 Checkpoint saved every {self.checkpoint_interval} documents\n")
        
        # Process with thread pool
        processed_count = 0
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            # Submit all tasks
            future_to_doc = {executor.submit(self.process_document, doc, reprocess_all): doc 
                           for doc in documents}
            
            # Process as they complete
            with tqdm(total=total_docs, desc="Processing") as pbar:
                for future in as_completed(future_to_doc):
                    doc = future_to_doc[future]
                    try:
                        future.result()
                    except Exception as e:
                        self.checkpoint_manager.mark_failed(doc, str(e))
                    
                    processed_count += 1
                    pbar.update(1)
                    
                    # Save checkpoint periodically
                    if processed_count % self.checkpoint_interval == 0:
                        self.checkpoint_manager.save_checkpoint()
                        self.log_progress(total_docs)
        
        # Final checkpoint save
        self.checkpoint_manager.save_checkpoint()
        self.checkpoint_manager.save_failed_documents_report()
        
        # Print final summary
        stats = self.checkpoint_manager.get_stats()
        elapsed_time = (datetime.now() - datetime.fromisoformat(self.checkpoint_manager.checkpoint['start_time'])).total_seconds()
        
        print("\n" + "="*80)
        print("=== Extraction Complete ===")
        print(f"✓ Processed: {stats['processed']}")
        print(f"⊘ Skipped: {stats['skipped']}")
        print(f"✗ Failed: {stats['failed']}")
        print(f"⏱ Time: {elapsed_time/3600:.2f} hours")
        print(f"💰 Total Cost: ${stats['total_cost']:.2f}")
        print(f"📊 Tokens: {stats['total_input_tokens']:,} input, {stats['total_output_tokens']:,} output")
        if stats['failed'] > 0:
            print(f"📄 Failed documents report: {FAILED_DOCS_FILE}")
        print("="*80)
        print("\n📊 NEXT STEP:")
        print("Run: python simple_taxonomy_mapper_scale.py")
        print("="*80)


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Scalable USAID Metadata Extractor (100K+ docs)')
    parser.add_argument('--max-files', type=int, default=MAX_FILES, help='Max files to process (0=all)')
    parser.add_argument('--reprocess-all', action='store_true', help='Reprocess existing metadata')
    parser.add_argument('--workers', type=int, default=5, help='Number of parallel workers (default: 5)')
    parser.add_argument('--checkpoint-interval', type=int, default=10, help='Save checkpoint every N docs')
    parser.add_argument('--reset-checkpoint', action='store_true', help='Reset checkpoint and start fresh')
    
    args = parser.parse_args()
    
    # Auto-reset checkpoint if reprocessing all (to avoid cumulative stats)
    if args.reprocess_all and not args.reset_checkpoint:
        print("\n⚠️  NOTE: Using --reprocess-all without --reset-checkpoint")
        print("   Stats will be cumulative. Consider using both flags:")
        print("   python simple_metadata_extractor_scale.py --reprocess-all --reset-checkpoint\n")
    
    # Reset checkpoint if requested
    if args.reset_checkpoint:
        if os.path.exists(CHECKPOINT_FILE):
            os.remove(CHECKPOINT_FILE)
            print("✓ Checkpoint reset")
    
    print("="*80)
    print("=== Scalable USAID Metadata Extractor (100K+ docs) ===")
    print("="*80)
    print(f"\nS3 Bucket: {S3_BUCKET}")
    print(f"S3 Prefix: {S3_PREFIX}")
    print(f"Metadata Prefix: {S3_METADATA_PREFIX}")
    print(f"Groq Model: {GROQ_MODEL}")
    print(f"Max Files: {args.max_files if args.max_files > 0 else 'All'}")
    print(f"Workers: {args.workers}")
    print(f"Checkpoint: {CHECKPOINT_FILE}")
    
    print("\n🚀 FEATURES:")
    print("   ✓ Exponential retry with backoff")
    print("   ✓ Checkpointing (resume from failure)")
    print("   ✓ Adaptive rate limiting")
    print("   ✓ Parallel processing")
    print("   ✓ Progress logging")
    print("   ✓ Cost tracking")
    print("   ✓ Failed documents report")
    
    print("\n📋 Extracting 9 Essential Fields:")
    print("   1. title")
    print("   2. region (raw)")
    print("   3. country (raw array)")
    print("   4. summary (200-500 words)")
    print("   5. keywords (20-30 terms)")
    print("   6. fiscal_year (raw)")
    print("   7. document_date (raw)")
    print("   8. sectors (raw)")
    print("   9. target_beneficiaries (raw)")
    print("\n")
    
    extractor = ScalableMetadataExtractor(
        max_workers=args.workers,
        checkpoint_interval=args.checkpoint_interval
    )
    extractor.process_all_documents(
        max_files=args.max_files,
        reprocess_all=args.reprocess_all
    )


if __name__ == "__main__":
    main()

