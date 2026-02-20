#!/usr/bin/env python3
"""
Simplified USAID Metadata Extractor - Essential Fields Only
Extracts only 7 critical fields for efficient RAG retrieval
"""

import os
import json
import boto3
import time
from groq import Groq
from typing import Dict, List, Optional
from dotenv import load_dotenv
from datetime import datetime
from tqdm import tqdm
import re

load_dotenv()

# Configuration
S3_BUCKET = os.getenv('S3_BUCKET')
S3_PREFIX = os.getenv('S3_PREFIX', '')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')
GROQ_API_KEY = os.getenv('GROQ_API_KEY')
GROQ_MODEL = os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')
MAX_FILES = int(os.getenv('MAX_FILES_TO_PROCESS', '0'))

# Supported file extensions
SUPPORTED_EXTENSIONS = ('.txt', '.pdf', '.md')

# Initialize clients
s3_client = boto3.client('s3', region_name=AWS_REGION)
groq_client = Groq(api_key=GROQ_API_KEY)

# Simplified extraction prompt - focused on 9 essential fields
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


class SimpleMetadataExtractor:
    """Simplified metadata extractor focusing on 9 essential fields"""
    
    def __init__(self):
        self.s3_client = s3_client
        self.groq_client = groq_client
        self.stats = {
            'processed': 0,
            'skipped': 0,
            'failed': 0,
            'no_region': 0,
            'no_country': 0,
            'no_summary': 0,
            'no_document_date': 0
        }
    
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
        """Download document from S3"""
        try:
            response = self.s3_client.get_object(Bucket=S3_BUCKET, Key=s3_key)
            content = response['Body'].read()
            
            # Try UTF-8 first, fallback to latin-1
            try:
                return content.decode('utf-8')
            except UnicodeDecodeError:
                return content.decode('latin-1', errors='ignore')
        
        except Exception as e:
            print(f"  ❌ Error downloading {s3_key}: {e}")
            return None
    
    def extract_metadata_with_groq(self, document_text: str, s3_key: str) -> Optional[Dict]:
        """Extract simplified metadata using Groq API"""
        try:
            # Truncate document if too long (keep first 12000 chars for better context)
            if len(document_text) > 12000:
                document_text = document_text[:12000] + "\n\n[Document truncated for processing]"
            
            # Create prompt
            prompt = METADATA_EXTRACTION_PROMPT.format(document_text=document_text)
            
            # Call Groq API with JSON mode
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
                response_format={"type": "json_object"}  # Force JSON mode
            )
            
            # Parse response
            response_text = response.choices[0].message.content.strip()
            
            # Extract JSON if wrapped in markdown
            if '```json' in response_text:
                response_text = response_text.split('```json')[1].split('```')[0].strip()
            elif '```' in response_text:
                response_text = response_text.split('```')[1].split('```')[0].strip()
            
            metadata = json.loads(response_text)
            
            # Add source information
            metadata['s3_key'] = s3_key
            
            return metadata
        
        except json.JSONDecodeError as e:
            print(f"  ❌ JSON parsing error: {e}")
            return None
        
        except Exception as e:
            print(f"  ❌ Error extracting metadata: {e}")
            return None
    
    def validate_and_clean_metadata(self, metadata: Dict, document_text: str, s3_key: str) -> Dict:
        """Validate and clean extracted metadata"""
        cleaned = {}
        
        # 1. Title (required)
        cleaned['title'] = str(metadata.get('title', os.path.basename(s3_key)))[:500]
        
        # 2. Region (keep raw value, will be mapped later)
        region = metadata.get('region')
        # Handle if region is accidentally an array - take first element
        if isinstance(region, list):
            region = region[0] if region else None
        if region and str(region).strip() and str(region).lower() not in ['none', 'null', 'unknown', '']:
            cleaned['region'] = str(region).strip()
        else:
            cleaned['region'] = 'unknown'
            self.stats['no_region'] += 1
        
        # 3. Country (array - documents can mention multiple countries)
        countries = metadata.get('country', [])
        if isinstance(countries, list):
            # Clean and filter valid countries
            cleaned_countries = []
            for c in countries:
                if c and str(c).strip() and str(c).lower() not in ['none', 'null', 'unknown', '']:
                    cleaned_countries.append(str(c).strip())
            cleaned['country'] = cleaned_countries if cleaned_countries else ['unknown']
        elif countries:
            # If single string, convert to array
            cleaned['country'] = [str(countries).strip()]
        else:
            cleaned['country'] = ['unknown']
            
        if cleaned['country'] == ['unknown']:
            self.stats['no_country'] += 1
        
        # 4. Summary (critical - generate fallback if needed)
        # Increased to 5000 chars to allow for rich 200-500 word summaries
        summary = metadata.get('summary', '')
        if summary and len(str(summary).strip()) > 50:
            cleaned['summary'] = str(summary).strip()[:5000]  # Limit to 5000 chars
        else:
            # Fallback: Use first paragraphs of document (more content)
            first_paras = document_text[:2000].strip()
            cleaned['summary'] = f"{cleaned['title']}. {first_paras}"[:5000]
            self.stats['no_summary'] += 1
        
        # 5. Keywords (array) - increased to 30 for richer metadata embedding
        keywords = metadata.get('keywords', [])
        if isinstance(keywords, list):
            cleaned['keywords'] = [str(k).strip() for k in keywords if k and str(k).strip()][:30]
        else:
            cleaned['keywords'] = []
        
        # Ensure at least some keywords exist (extract from title and summary)
        if len(cleaned['keywords']) < 5:
            # Extract words > 4 chars from title and summary as fallback keywords
            text = f"{cleaned['title']} {cleaned['summary']}"
            words = re.findall(r'\b[A-Za-z]{5,}\b', text)
            additional_keywords = list(set(words))[:15]
            cleaned['keywords'].extend(additional_keywords)
            cleaned['keywords'] = list(set(cleaned['keywords']))[:30]
        
        # 6. Fiscal Year (keep raw, will be standardized later) - ARRAY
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
        
        # 7. Document Date (keep raw, will be standardized later)
        document_date = metadata.get('document_date')
        # Handle if document_date is accidentally an array - take first element
        if isinstance(document_date, list):
            document_date = document_date[0] if document_date else None
        if document_date and str(document_date).strip() and str(document_date).lower() not in ['none', 'null', 'unknown', '']:
            cleaned['document_date'] = str(document_date).strip()[:50]
        else:
            # Try to extract year from document text (look for common date patterns)
            date_match = re.search(r'(?:Date|Published|Released|Issued):\s*([A-Za-z]+ \d{1,2},? \d{4}|\d{4}-\d{2}-\d{2}|\d{4})', 
                                 document_text[:5000], re.IGNORECASE)
            if date_match:
                cleaned['document_date'] = date_match.group(1).strip()
            else:
                cleaned['document_date'] = 'unknown'
                self.stats['no_document_date'] += 1
        
        # 8. Sectors (array, keep raw, will be mapped later)
        sectors = metadata.get('sectors', [])
        if isinstance(sectors, list):
            cleaned['sectors'] = [str(s).strip() for s in sectors if s and str(s).strip()][:10]
        else:
            cleaned['sectors'] = []
        
        if not cleaned['sectors']:
            cleaned['sectors'] = ['unknown']
        
        # 9. Target Beneficiaries (array, keep raw, will be mapped later)
        beneficiaries = metadata.get('target_beneficiaries', [])
        if isinstance(beneficiaries, list):
            cleaned['target_beneficiaries'] = [str(b).strip() for b in beneficiaries if b and str(b).strip()][:10]
        else:
            cleaned['target_beneficiaries'] = []
        
        if not cleaned['target_beneficiaries']:
            cleaned['target_beneficiaries'] = ['unknown']
        
        # Add source information
        cleaned['s3_key'] = metadata.get('s3_key')
        
        return cleaned
    
    def save_metadata(self, metadata: Dict, s3_key: str) -> bool:
        """Save metadata to S3"""
        try:
            filename = os.path.basename(s3_key)
            metadata_key = f"{S3_METADATA_PREFIX}{filename}.metadata.json"
            
            self.s3_client.put_object(
                Bucket=S3_BUCKET,
                Key=metadata_key,
                Body=json.dumps(metadata, indent=2, ensure_ascii=False),
                ContentType='application/json'
            )
            
            return True
        
        except Exception as e:
            print(f"  ❌ Error saving metadata: {e}")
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
        print(f"\nProcessing: {s3_key}")
        
        # Check if metadata already exists
        if not reprocess and self.metadata_exists(s3_key):
            print(f"  ℹ️  Metadata exists, skipping")
            self.stats['skipped'] += 1
            return True
        
        # Download document
        document_text = self.download_document(s3_key)
        if not document_text or len(document_text.strip()) < 100:
            print(f"  ❌ Document too short or empty")
            self.stats['failed'] += 1
            return False
        
        # Extract metadata
        metadata = self.extract_metadata_with_groq(document_text, s3_key)
        if not metadata:
            self.stats['failed'] += 1
            return False
        
        # Validate and clean
        cleaned_metadata = self.validate_and_clean_metadata(metadata, document_text, s3_key)
        
        # Save to S3
        if self.save_metadata(cleaned_metadata, s3_key):
            print(f"  ✓ Saved metadata")
            print(f"    - Region: {cleaned_metadata['region']}")
            print(f"    - Country: {cleaned_metadata['country']}")
            print(f"    - Sectors: {', '.join(cleaned_metadata['sectors'][:3])}")
            print(f"    - Keywords: {len(cleaned_metadata['keywords'])}")
            self.stats['processed'] += 1
            return True
        else:
            self.stats['failed'] += 1
            return False
    
    def process_all_documents(self, max_files: int = 0, reprocess_all: bool = False):
        """Process all documents"""
        documents = self.list_documents()
        
        if not documents:
            print("No documents found")
            return
        
        print(f"✓ Found {len(documents)} documents")
        
        if max_files > 0 and max_files < len(documents):
            documents = documents[:max_files]
            print(f"Processing first {max_files} documents\n")
        
        # Process with progress bar
        for s3_key in tqdm(documents, desc="Extracting metadata"):
            self.process_document(s3_key, reprocess=reprocess_all)
            time.sleep(0.5)  # Rate limiting
        
        # Print summary
        print("\n" + "="*80)
        print("=== Extraction Complete ===")
        print(f"✓ Processed: {self.stats['processed']}")
        print(f"⊘ Skipped: {self.stats['skipped']}")
        print(f"✗ Failed: {self.stats['failed']}")
        print(f"⚠ Missing region: {self.stats['no_region']}")
        print(f"⚠ Missing country: {self.stats['no_country']}")
        print(f"⚠ Weak summary: {self.stats['no_summary']}")
        print("="*80)
        print("\n📊 NEXT STEP:")
        print("Run: python simple_taxonomy_mapper.py")
        print("(This will standardize regions, countries, sectors, beneficiaries, fiscal years)")
        print("="*80)


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Simplified USAID Metadata Extractor')
    parser.add_argument('--max-files', type=int, default=MAX_FILES, help='Max files to process (0=all)')
    parser.add_argument('--reprocess-all', action='store_true', help='Reprocess existing metadata')
    
    args = parser.parse_args()
    
    print("="*80)
    print("=== Simplified USAID Metadata Extractor ===")
    print("="*80)
    print(f"\nS3 Bucket: {S3_BUCKET}")
    print(f"S3 Prefix: {S3_PREFIX}")
    print(f"Metadata Prefix: {S3_METADATA_PREFIX}")
    print(f"Groq Model: {GROQ_MODEL}")
    print(f"Max Files: {args.max_files if args.max_files > 0 else 'All'}")
    print("\n📋 Extracting 7 Essential Fields:")
    print("   1. title")
    print("   2. region (raw - will be mapped)")
    print("   3. country (raw - will be mapped) [ARRAY]")
    print("   4. summary (rich, 100-200 words)")
    print("   5. keywords (15-20 terms)")
    print("   6. fiscal_year (raw - will be standardized) [ARRAY]")
    print("   7. document_date (raw - will be standardized)")
    print("   8. sectors (raw - will be mapped) [ARRAY]")
    print("   9. target_beneficiaries (raw - will be mapped) [ARRAY]")
    print("\n")
    
    extractor = SimpleMetadataExtractor()
    extractor.process_all_documents(
        max_files=args.max_files,
        reprocess_all=args.reprocess_all
    )


if __name__ == "__main__":
    main()

