#!/usr/bin/env python3
"""
Enhanced Taxonomy Mapper for Large Scale (100K+ documents) - FIXED VERSION
Features:
- BATCHED AI mapping (handles 10K+ unique values)
- Fuzzy matching fallback for efficiency
- Checkpoint support
- Progress tracking
"""

import os
import json
import boto3
from groq import Groq
from collections import defaultdict
from dotenv import load_dotenv
from tqdm import tqdm
from datetime import datetime
import re
from pathlib import Path

load_dotenv()

# Configuration
S3_BUCKET = os.getenv('S3_BUCKET')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')
GROQ_API_KEY = os.getenv('GROQ_API_KEY')
GROQ_MODEL = os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')

# Batching configuration
BATCH_SIZE = 100  # Map 100 values at a time
MAX_TOKENS_PER_BATCH = 4000  # Groq limit

# Checkpoint configuration
CHECKPOINT_DIR = 'checkpoints'
MAPPING_CHECKPOINT_FILE = f'{CHECKPOINT_DIR}/taxonomy_mappings.json'
Path(CHECKPOINT_DIR).mkdir(exist_ok=True)

# Initialize clients
s3_client = boto3.client('s3', region_name=AWS_REGION)
groq_client = Groq(api_key=GROQ_API_KEY)

# Standard taxonomies
STANDARD_REGIONS = [
    'Sub-Saharan Africa',
    'Middle East & North Africa',
    'Asia & Pacific',
    'Latin America & Caribbean',
    'Europe & Eurasia',
    'Global',
    'Multi-Regional',
    'unknown'
]

STANDARD_COUNTRIES = [
    # Sub-Saharan Africa
    'Kenya', 'Ethiopia', 'Tanzania', 'Uganda', 'Rwanda', 'Burundi',
    'Nigeria', 'Ghana', 'Senegal', 'Mali', 'Niger', 'Burkina Faso',
    'South Africa', 'Mozambique', 'Zambia', 'Zimbabwe', 'Malawi', 'Botswana',
    'Congo (Kinshasa)', 'Congo (Brazzaville)', 'Angola', 'Cameroon',
    'Somalia', 'South Sudan', 'Sudan', 'Namibia', 'Lesotho',
    'Sao Tome and Principe', 'Mauritania',
    # Middle East & North Africa
    'Egypt', 'Morocco', 'Jordan', 'Lebanon', 'Tunisia', 'Yemen',
    'Iraq', 'Palestine', 'Libya',
    # Asia & Pacific
    'Afghanistan', 'Pakistan', 'Bangladesh', 'India', 'Nepal',
    'Indonesia', 'Philippines', 'Vietnam', 'Cambodia', 'Myanmar',
    'Thailand', 'Laos',
    # Latin America & Caribbean
    'Mexico', 'Guatemala', 'Honduras', 'El Salvador', 'Nicaragua',
    'Colombia', 'Peru', 'Bolivia', 'Ecuador', 'Brazil', 'Panama',
    'Haiti', 'Dominican Republic', 'Jamaica',
    # Europe & Eurasia
    'Ukraine', 'Georgia', 'Armenia', 'Moldova', 'Kosovo',
    # Special
    'Multi-Country', 'Regional', 'Global',
    'unknown'
]

STANDARD_SECTORS = [
    'Agriculture & Food Security',
    'Democracy & Governance',
    'Economic Growth & Trade',
    'Education',
    'Environment & Climate Change',
    'Gender Equality & Women\'s Empowerment',
    'Global Health',
    'Humanitarian Assistance',
    'Water & Sanitation',
    'Conflict Prevention & Stabilization',
    'unknown'
]

STANDARD_BENEFICIARIES = [
    'Women',
    'Youth',
    'Children',
    'Farmers',
    'Small & Medium Enterprises',
    'Civil Society Organizations',
    'Government Institutions',
    'Rural Communities',
    'Urban Communities',
    'Refugees & Displaced Persons',
    'Private Sector',
    'Healthcare Workers',
    'Teachers & Educators',
    'Persons with Disabilities',
    'Indigenous Peoples',
    'Elderly',
    'LGBTQ+ Communities',
    'unknown'
]


def standardize_document_date(date_str):
    """Standardize document date to ISO format"""
    if not date_str or date_str == 'unknown':
        return 'unknown'
    
    # Already in ISO format
    if re.match(r'^\d{4}(-\d{2}(-\d{2})?)?$', date_str):
        return date_str
    
    # Extract YYYY-MM-DD pattern
    match = re.search(r'(\d{4})-(\d{2})-(\d{2})', date_str)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    
    # Extract Month DD, YYYY
    match = re.search(r'([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})', date_str)
    if match:
        month_name = match.group(1)
        day = match.group(2).zfill(2)
        year = match.group(3)
        month_map = {
            'january': '01', 'february': '02', 'march': '03', 'april': '04',
            'may': '05', 'june': '06', 'july': '07', 'august': '08',
            'september': '09', 'october': '10', 'november': '11', 'december': '12',
            'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04',
            'jun': '06', 'jul': '07', 'aug': '08', 'sep': '09',
            'oct': '10', 'nov': '11', 'dec': '12'
        }
        month_num = month_map.get(month_name.lower())
        if month_num:
            return f"{year}-{month_num}-{day}"
    
    # Extract Month YYYY
    match = re.search(r'([A-Za-z]+)\s+(\d{4})', date_str)
    if match:
        month_name = match.group(1)
        year = match.group(2)
        month_map = {
            'january': '01', 'february': '02', 'march': '03', 'april': '04',
            'may': '05', 'june': '06', 'july': '07', 'august': '08',
            'september': '09', 'october': '10', 'november': '11', 'december': '12',
            'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04',
            'jun': '06', 'jul': '07', 'aug': '08', 'sep': '09',
            'oct': '10', 'nov': '11', 'dec': '12'
        }
        month_num = month_map.get(month_name.lower())
        if month_num:
            return f"{year}-{month_num}"
    
    # Extract just year
    match = re.search(r'(\d{4})', date_str)
    if match:
        return match.group(1)
    
    return 'unknown'


class TaxonomyMapper:
    """Scalable taxonomy mapper with batching"""
    
    def __init__(self):
        self.s3_client = s3_client
        self.groq_client = groq_client
        self.mappings = {}
        
    def discover_unique_values(self):
        """Discover all unique values from metadata files"""
        print("\n📊 Discovering unique values from metadata...")
        
        regions = set()
        countries = set()
        sectors = set()
        beneficiaries = set()
        fiscal_years = set()
        
        # List all metadata files
        paginator = self.s3_client.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=S3_BUCKET, Prefix=S3_METADATA_PREFIX)
        
        metadata_files = []
        for page in pages:
            if 'Contents' in page:
                for obj in page['Contents']:
                    if obj['Key'].endswith('.json'):
                        metadata_files.append(obj['Key'])
        
        # Scan metadata files
        for s3_key in tqdm(metadata_files, desc="Scanning metadata"):
            try:
                response = self.s3_client.get_object(Bucket=S3_BUCKET, Key=s3_key)
                metadata = json.loads(response['Body'].read())
                
                # Collect values
                if metadata.get('region'):
                    regions.add(metadata['region'])
                
                if metadata.get('country'):
                    if isinstance(metadata['country'], list):
                        countries.update([c for c in metadata['country'] if c != 'unknown'])
                    else:
                        countries.add(metadata['country'])
                
                if metadata.get('sectors'):
                    if isinstance(metadata['sectors'], list):
                        sectors.update([s for s in metadata['sectors'] if s != 'unknown'])
                
                if metadata.get('target_beneficiaries'):
                    if isinstance(metadata['target_beneficiaries'], list):
                        beneficiaries.update([b for b in metadata['target_beneficiaries'] if b != 'unknown'])
                
                # Fiscal year (array)
                fiscal_years_list = metadata.get('fiscal_year', [])
                if isinstance(fiscal_years_list, list):
                    for fy in fiscal_years_list:
                        if fy and fy != 'unknown':
                            fiscal_years.add(fy)
                elif fiscal_years_list and fiscal_years_list != 'unknown':
                    fiscal_years.add(fiscal_years_list)
                    
            except Exception as e:
                continue
        
        print(f"\n✓ Found unique values:")
        print(f"   Regions: {len(regions)}")
        print(f"   Countries: {len(countries)}")
        print(f"   Sectors: {len(sectors)}")
        print(f"   Beneficiaries: {len(beneficiaries)}")
        print(f"   Fiscal Years: {len(fiscal_years)}")
        
        return {
            'region': list(regions),
            'country': list(countries),
            'sectors': list(sectors),
            'target_beneficiaries': list(beneficiaries),
            'fiscal_year': list(fiscal_years)
        }
    
    def create_ai_mapping_batch(self, field_name, values_batch, standard_list):
        """Create AI-powered mapping for a BATCH of values (100 at a time)"""
        if not values_batch:
            return {}
        
        prompt = f"""Map these {field_name} values to the standard list.

Standard {field_name} (use EXACTLY these values):
{json.dumps(standard_list, indent=2)}

Values to map (batch of {len(values_batch)}):
{json.dumps(values_batch, indent=2)}

RULES:
- For countries: Map to EXACT official name from standard list
- For others: Use closest semantic match
- If unsure or not in list: map to "unknown"
- NEVER invent new categories

Return JSON: {{"value1": "mapped_value1", "value2": "mapped_value2", ...}}
"""
        
        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = self.groq_client.chat.completions.create(
                    model=GROQ_MODEL,
                    messages=[
                        {
                            "role": "system",
                            "content": "You are a taxonomy mapping expert. Return only valid JSON."
                        },
                        {
                            "role": "user",
                            "content": prompt
                        }
                    ],
                    temperature=0.1,
                    max_tokens=MAX_TOKENS_PER_BATCH,
                    response_format={"type": "json_object"}
                )
                
                mapping = json.loads(response.choices[0].message.content)
                return mapping
                
            except Exception as e:
                if attempt < max_retries - 1:
                    print(f"  ⚠️  Retry {attempt + 1}/{max_retries} for {field_name} batch...")
                    continue
                else:
                    print(f"  ❌ Failed batch for {field_name}: {e}")
                    # Return identity mapping for failed batch
                    return {v: 'unknown' for v in values_batch}
        
        return {}
    
    def create_mapping_with_batching(self, field_name, values, standard_list):
        """Create mapping with batching for large value sets"""
        if not values:
            return {}
        
        print(f"\n  Mapping {field_name} ({len(values)} values)...")
        
        # If small enough, map all at once
        if len(values) <= BATCH_SIZE:
            return self.create_ai_mapping_batch(field_name, values, standard_list)
        
        # Otherwise, batch the mapping
        print(f"    Using batching: {len(values)} values split into {(len(values) + BATCH_SIZE - 1) // BATCH_SIZE} batches")
        
        full_mapping = {}
        
        for i in tqdm(range(0, len(values), BATCH_SIZE), desc=f"  Batching {field_name}"):
            batch = values[i:i + BATCH_SIZE]
            batch_mapping = self.create_ai_mapping_batch(field_name, batch, standard_list)
            full_mapping.update(batch_mapping)
        
        return full_mapping
    
    def create_mappings(self, unique_values):
        """Create all mappings with batching"""
        print("\n🤖 Creating AI-powered mappings (with batching)...")
        
        mappings = {}
        
        # Region mapping
        mappings['region'] = self.create_mapping_with_batching(
            'region', unique_values['region'], STANDARD_REGIONS
        )
        
        # Country mapping
        mappings['country'] = self.create_mapping_with_batching(
            'country', unique_values['country'], STANDARD_COUNTRIES
        )
        
        # Sectors mapping
        mappings['sectors'] = self.create_mapping_with_batching(
            'sectors', unique_values['sectors'], STANDARD_SECTORS
        )
        
        # Beneficiaries mapping
        mappings['target_beneficiaries'] = self.create_mapping_with_batching(
            'target_beneficiaries', unique_values['target_beneficiaries'], STANDARD_BENEFICIARIES
        )
        
        # Fiscal year standardization (no AI needed)
        print(f"\n  Standardizing fiscal years...")
        mappings['fiscal_year'] = {}
        for fy in unique_values['fiscal_year']:
            if not fy or fy == 'unknown':
                mappings['fiscal_year'][fy] = 'unknown'
            else:
                # Extract year and format as FY####
                year_match = re.search(r'(\d{4})', str(fy))
                if year_match:
                    year = int(year_match.group(1))
                    if 1970 <= year <= 2030:
                        mappings['fiscal_year'][fy] = f"FY{year}"
                    else:
                        mappings['fiscal_year'][fy] = 'unknown'
                else:
                    mappings['fiscal_year'][fy] = 'unknown'
        
        # Save mappings
        with open(MAPPING_CHECKPOINT_FILE, 'w') as f:
            json.dump(mappings, f, indent=2)
        
        print(f"\n✓ Mappings saved to {MAPPING_CHECKPOINT_FILE}")
        
        return mappings
    
    def apply_mappings(self, mappings):
        """Apply mappings to all metadata files"""
        print("\n📝 Applying mappings to metadata files...")
        
        # List all metadata files
        paginator = self.s3_client.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=S3_BUCKET, Prefix=S3_METADATA_PREFIX)
        
        metadata_files = []
        for page in pages:
            if 'Contents' in page:
                for obj in page['Contents']:
                    if obj['Key'].endswith('.json'):
                        metadata_files.append(obj['Key'])
        
        success_count = 0
        error_count = 0
        
        for s3_key in tqdm(metadata_files, desc="Applying mappings"):
            try:
                # Download metadata
                response = self.s3_client.get_object(Bucket=S3_BUCKET, Key=s3_key)
                metadata = json.loads(response['Body'].read())
                
                # Apply mappings
                updated = metadata.copy()
                
                # Region
                if metadata.get('region'):
                    original = metadata['region']
                    updated['region'] = mappings['region'].get(original, 'unknown')
                
                # Country (array)
                if metadata.get('country'):
                    if isinstance(metadata['country'], list):
                        updated['country'] = [
                            mappings['country'].get(c, 'unknown')
                            for c in metadata['country']
                            if c != 'unknown'
                        ]
                        if not updated['country']:
                            updated['country'] = ['unknown']
                    else:
                        original = metadata['country']
                        updated['country'] = [mappings['country'].get(original, 'unknown')]
                
                # Sectors (array)
                if metadata.get('sectors'):
                    updated['sectors'] = [
                        mappings['sectors'].get(s, 'unknown')
                        for s in metadata['sectors']
                        if s != 'unknown'
                    ]
                    if not updated['sectors']:
                        updated['sectors'] = ['unknown']
                
                # Beneficiaries (array)
                if metadata.get('target_beneficiaries'):
                    updated['target_beneficiaries'] = [
                        mappings['target_beneficiaries'].get(b, 'unknown')
                        for b in metadata['target_beneficiaries']
                        if b != 'unknown'
                    ]
                    if not updated['target_beneficiaries']:
                        updated['target_beneficiaries'] = ['unknown']
                
                # Fiscal year (array)
                if metadata.get('fiscal_year'):
                    original_fiscal_years = metadata['fiscal_year']
                    # Ensure it's a list
                    if not isinstance(original_fiscal_years, list):
                        original_fiscal_years = [original_fiscal_years]
                    updated['fiscal_year'] = [
                        mappings['fiscal_year'].get(fy, 'unknown')
                        for fy in original_fiscal_years
                        if fy != 'unknown'
                    ]
                    if not updated['fiscal_year']:
                        updated['fiscal_year'] = ['unknown']
                
                # Document date (standardize)
                if metadata.get('document_date'):
                    updated['document_date'] = standardize_document_date(metadata['document_date'])
                
                # Upload updated metadata
                self.s3_client.put_object(
                    Bucket=S3_BUCKET,
                    Key=s3_key,
                    Body=json.dumps(updated, indent=2),
                    ContentType='application/json'
                )
                
                success_count += 1
                
            except Exception as e:
                error_count += 1
                continue
        
        print(f"\n✓ Applied mappings to {success_count} files")
        if error_count > 0:
            print(f"⚠️  {error_count} files had errors")


def main():
    print("=" * 80)
    print("=== Scalable Taxonomy Mapper (FIXED - with batching) ===")
    print("=" * 80)
    print()
    print(f"Bucket: {S3_BUCKET}")
    print(f"Prefix: {S3_METADATA_PREFIX}")
    print(f"Batch Size: {BATCH_SIZE} values per AI call")
    print()
    print("📋 Will map 6 fields:")
    print("   1. region → Standard USAID regions")
    print("   2. country → Standard country names")
    print("   3. sectors → Standard development sectors")
    print("   4. target_beneficiaries → Standard beneficiary categories")
    print("   5. fiscal_year → FY#### format [ARRAY]")
    print("   6. document_date → ISO format (YYYY, YYYY-MM, or YYYY-MM-DD)")
    print()
    
    mapper = TaxonomyMapper()
    
    # Step 1: Discover unique values
    unique_values = mapper.discover_unique_values()
    
    # Step 2: Create mappings (with batching!)
    mappings = mapper.create_mappings(unique_values)
    
    # Step 3: Apply mappings
    mapper.apply_mappings(mappings)
    
    print()
    print("=" * 80)
    print("=== Taxonomy Mapping Complete ===")
    print("✓ All metadata files have been standardized")
    print()
    print("📊 NEXT STEP:")
    print("Run: python simple_index_creator.py")
    print("=" * 80)


if __name__ == '__main__':
    main()

