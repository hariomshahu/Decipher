#!/usr/bin/env python3
"""
Enhanced Taxonomy Mapper for Large Scale (100K+ documents)
Features:
- Batch processing with checkpointing
- Parallel value mapping
- Progress tracking
- Compatible with extraction checkpoints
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

# Checkpoint configuration
CHECKPOINT_DIR = 'checkpoints'
MAPPING_CHECKPOINT_FILE = f'{CHECKPOINT_DIR}/taxonomy_mapping_checkpoint.json'

# Initialize clients
s3_client = boto3.client('s3', region_name=AWS_REGION)
groq_client = Groq(api_key=GROQ_API_KEY)

# Standard taxonomies (same as original)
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
    'People with Disabilities',
    'Indigenous Peoples',
    'General Population',
    'unknown'
]


def standardize_fiscal_year(fy_str):
    """Standardize fiscal year to FY#### format"""
    if not fy_str or fy_str == 'unknown':
        return 'unknown'
    
    if re.match(r'^FY\d{4}$', fy_str):
        return fy_str
    
    match = re.search(r'(\d{4})', fy_str)
    if match:
        return f"FY{match.group(1)}"
    
    match = re.search(r'FY\s?(\d{2})', fy_str, re.IGNORECASE)
    if match:
        two_digit = int(match.group(1))
        full_year = 2000 + two_digit if two_digit < 50 else 1900 + two_digit
        return f"FY{full_year}"
    
    return 'unknown'


def standardize_document_date(date_str):
    """Standardize document date to ISO format"""
    if not date_str or date_str == 'unknown':
        return 'unknown'
    
    if re.match(r'^\d{4}(-\d{2}(-\d{2})?)?$', date_str):
        return date_str
    
    match = re.search(r'(\d{4})-(\d{2})-(\d{2})', date_str)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    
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
    
    match = re.search(r'(\d{4})', date_str)
    if match:
        return match.group(1)
    
    return 'unknown'


class ScalableTaxonomyMapper:
    """Enhanced taxonomy mapper for large scale"""
    
    def __init__(self):
        self.s3_client = s3_client
        self.groq_client = groq_client
        self.checkpoint = self._load_checkpoint()
    
    def _load_checkpoint(self):
        """Load mapping checkpoint"""
        Path(CHECKPOINT_DIR).mkdir(exist_ok=True)
        
        if os.path.exists(MAPPING_CHECKPOINT_FILE):
            try:
                with open(MAPPING_CHECKPOINT_FILE, 'r') as f:
                    return json.load(f)
            except:
                pass
        
        return {
            'mapped_documents': [],
            'start_time': datetime.now().isoformat(),
            'stats': {
                'total': 0,
                'mapped': 0,
                'failed': 0
            }
        }
    
    def _save_checkpoint(self):
        """Save checkpoint"""
        try:
            with open(MAPPING_CHECKPOINT_FILE, 'w') as f:
                json.dump(self.checkpoint, f, indent=2)
        except Exception as e:
            print(f"Warning: Failed to save checkpoint: {e}")
    
    def list_metadata_files(self):
        """List all metadata files"""
        try:
            paginator = self.s3_client.get_paginator('list_objects_v2')
            pages = paginator.paginate(Bucket=S3_BUCKET, Prefix=S3_METADATA_PREFIX)
            
            metadata_files = []
            for page in pages:
                if 'Contents' in page:
                    for obj in page['Contents']:
                        key = obj['Key']
                        if key.endswith('.metadata.json'):
                            metadata_files.append(key)
            
            return metadata_files
        
        except Exception as e:
            print(f"Error listing metadata files: {e}")
            return []
    
    def download_metadata(self, s3_key):
        """Download metadata file"""
        try:
            response = self.s3_client.get_object(Bucket=S3_BUCKET, Key=s3_key)
            return json.loads(response['Body'].read().decode('utf-8'))
        except Exception as e:
            print(f"Error downloading {s3_key}: {e}")
            return None
    
    def save_metadata(self, metadata, s3_key):
        """Save metadata file"""
        try:
            self.s3_client.put_object(
                Bucket=S3_BUCKET,
                Key=s3_key,
                Body=json.dumps(metadata, indent=2, ensure_ascii=False),
                ContentType='application/json'
            )
            return True
        except Exception as e:
            print(f"Error saving {s3_key}: {e}")
            return False
    
    def discover_unique_values(self):
        """Discover all unique values needing mapping"""
        print("\n📊 Discovering unique values from metadata...")
        
        metadata_files = self.list_metadata_files()
        if not metadata_files:
            print("No metadata files found")
            return None
        
        unique_values = {
            'region': set(),
            'country': set(),
            'sectors': set(),
            'target_beneficiaries': set(),
            'fiscal_year': set()
        }
        
        for metadata_file in tqdm(metadata_files, desc="Scanning metadata"):
            metadata = self.download_metadata(metadata_file)
            if not metadata:
                continue
            
            # Collect unique values
            if metadata.get('region'):
                unique_values['region'].add(metadata['region'])
            
            if metadata.get('country'):
                countries = metadata['country']
                if isinstance(countries, list):
                    for c in countries:
                        if c:
                            unique_values['country'].add(c)
                else:
                    unique_values['country'].add(countries)
            
            if metadata.get('sectors'):
                for s in metadata['sectors']:
                    if s:
                        unique_values['sectors'].add(s)
            
            if metadata.get('target_beneficiaries'):
                for b in metadata['target_beneficiaries']:
                    if b:
                        unique_values['target_beneficiaries'].add(b)
            
            # Fiscal year (array)
            fiscal_years = metadata.get('fiscal_year', [])
            if isinstance(fiscal_years, list):
                for fy in fiscal_years:
                    if fy and fy != 'unknown':
                        unique_values['fiscal_year'].add(fy)
            elif fiscal_years and fiscal_years != 'unknown':
                # Handle if accidentally stored as single value
                unique_values['fiscal_year'].add(fiscal_years)
        
        # Convert sets to sorted lists
        for key in unique_values:
            unique_values[key] = sorted(list(unique_values[key]))
        
        print(f"\n✓ Found unique values:")
        print(f"   Regions: {len(unique_values['region'])}")
        print(f"   Countries: {len(unique_values['country'])}")
        print(f"   Sectors: {len(unique_values['sectors'])}")
        print(f"   Beneficiaries: {len(unique_values['target_beneficiaries'])}")
        print(f"   Fiscal Years: {len(unique_values['fiscal_year'])}")
        
        return unique_values
    
    def create_ai_mapping(self, field_name, values, standard_list):
        """Create AI-powered mapping for values (with retry)"""
        if not values:
            return {}
        
        prompt = f"""Map these {field_name} values to the standard list.

Standard {field_name} (use EXACTLY these values):
{json.dumps(standard_list, indent=2)}

Values to map:
{json.dumps(values, indent=2)}

RULES:
For COUNTRIES:
- Use EXACT official names from standard list
- Map country to ITSELF if it exists in standard list (e.g., "Kenya" → "Kenya", "Lesotho" → "Lesotho")
- Only map if it's an ALTERNATE NAME of the same country:
  * "DRC" / "Democratic Republic of Congo" → "Congo (Kinshasa)"
  * "Republic of Congo" → "Congo (Brazzaville)"
  * "Burma" → "Myanmar"
  * "Swaziland" → "Eswatini"
- Provincial references (e.g., "Punjab") → map to parent country
- If country not in list → "unknown"
- NEVER map one country to a DIFFERENT country (e.g., Lesotho stays Lesotho, not South Africa!)

For OTHER FIELDS:
- Use closest semantic match
- Be conservative - if unsure, use "unknown"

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
                    max_tokens=2000,
                    response_format={"type": "json_object"}
                )
                
                response_text = response.choices[0].message.content.strip()
                mapping = json.loads(response_text)
                
                return mapping
            
            except Exception as e:
                if attempt < max_retries - 1:
                    print(f"  ⚠️  Retry {attempt+1}/{max_retries} for {field_name} mapping...")
                    continue
                print(f"  ❌ Failed to create mapping for {field_name}: {e}")
                return {}
        
        return {}
    
    def create_all_mappings(self, unique_values):
        """Create mappings for all fields"""
        print("\n🤖 Creating AI-powered mappings...")
        
        all_mappings = {}
        
        # Region mapping
        print("\n  Mapping regions...")
        all_mappings['region'] = self.create_ai_mapping('region', unique_values['region'], STANDARD_REGIONS)
        
        # Country mapping
        print("  Mapping countries...")
        all_mappings['country'] = self.create_ai_mapping('country', unique_values['country'], STANDARD_COUNTRIES)
        
        # Sectors mapping
        print("  Mapping sectors...")
        all_mappings['sectors'] = self.create_ai_mapping('sectors', unique_values['sectors'], STANDARD_SECTORS)
        
        # Beneficiaries mapping
        print("  Mapping beneficiaries...")
        all_mappings['target_beneficiaries'] = self.create_ai_mapping('target_beneficiaries', 
                                                                      unique_values['target_beneficiaries'], 
                                                                      STANDARD_BENEFICIARIES)
        
        # Fiscal year - auto standardization
        print("  Standardizing fiscal years...")
        all_mappings['fiscal_year'] = {
            fy: standardize_fiscal_year(fy) 
            for fy in unique_values['fiscal_year']
        }
        
        # Save mappings
        try:
            with open(f'{CHECKPOINT_DIR}/taxonomy_mappings.json', 'w') as f:
                json.dump(all_mappings, f, indent=2)
            print(f"\n✓ Mappings saved to {CHECKPOINT_DIR}/taxonomy_mappings.json")
        except:
            pass
        
        return all_mappings
    
    def apply_mapping(self, metadata, mappings):
        """Apply mappings to metadata"""
        updated = metadata.copy()
        
        # Map region
        if 'region' in mappings and metadata.get('region'):
            original = metadata['region']
            if original in mappings['region']:
                updated['region'] = mappings['region'][original]
        
        # Map country (array)
        if 'country' in mappings and metadata.get('country'):
            original_countries = metadata['country']
            if isinstance(original_countries, list):
                mapped_countries = []
                for country in original_countries:
                    if country in mappings['country']:
                        mapped = mappings['country'][country]
                        if mapped not in mapped_countries:
                            mapped_countries.append(mapped)
                    else:
                        mapped_countries.append(country)
                updated['country'] = mapped_countries
        
        # Map sectors
        if 'sectors' in mappings and metadata.get('sectors'):
            original_sectors = metadata['sectors']
            mapped_sectors = []
            for sector in original_sectors:
                if sector in mappings['sectors']:
                    mapped = mappings['sectors'][sector]
                    if mapped not in mapped_sectors:
                        mapped_sectors.append(mapped)
                else:
                    mapped_sectors.append(sector)
            updated['sectors'] = mapped_sectors
        
        # Map beneficiaries
        if 'target_beneficiaries' in mappings and metadata.get('target_beneficiaries'):
            original_beneficiaries = metadata['target_beneficiaries']
            mapped_beneficiaries = []
            for ben in original_beneficiaries:
                if ben in mappings['target_beneficiaries']:
                    mapped = mappings['target_beneficiaries'][ben]
                    if mapped not in mapped_beneficiaries:
                        mapped_beneficiaries.append(mapped)
                else:
                    mapped_beneficiaries.append(ben)
            updated['target_beneficiaries'] = mapped_beneficiaries
        
        # Standardize fiscal year (array)
        if 'fiscal_year' in mappings and metadata.get('fiscal_year'):
            original_fiscal_years = metadata['fiscal_year']
            # Ensure it's a list
            if not isinstance(original_fiscal_years, list):
                original_fiscal_years = [original_fiscal_years]
            mapped_fiscal_years = []
            for fy in original_fiscal_years:
                if fy in mappings['fiscal_year']:
                    mapped = mappings['fiscal_year'][fy]
                    if mapped not in mapped_fiscal_years:
                        mapped_fiscal_years.append(mapped)
                else:
                    standardized = standardize_fiscal_year(fy)
                    if standardized not in mapped_fiscal_years:
                        mapped_fiscal_years.append(standardized)
            updated['fiscal_year'] = mapped_fiscal_years
        
        # Standardize document date
        if metadata.get('document_date'):
            original = metadata['document_date']
            updated['document_date'] = standardize_document_date(original)
        
        return updated
    
    def process_all_metadata(self):
        """Process all metadata files"""
        # Discover unique values
        unique_values = self.discover_unique_values()
        if not unique_values:
            return
        
        # Create mappings
        all_mappings = self.create_all_mappings(unique_values)
        
        # Apply mappings to all metadata
        print("\n📝 Applying mappings to metadata files...")
        
        metadata_files = self.list_metadata_files()
        
        # Filter already processed
        unprocessed = [f for f in metadata_files if f not in self.checkpoint['mapped_documents']]
        
        if not unprocessed:
            print("All metadata files already mapped!")
            return
        
        print(f"Processing {len(unprocessed)} metadata files...\n")
        
        for metadata_file in tqdm(unprocessed, desc="Mapping"):
            # Download
            metadata = self.download_metadata(metadata_file)
            if not metadata:
                self.checkpoint['stats']['failed'] += 1
                continue
            
            # Apply mapping
            updated = self.apply_mapping(metadata, all_mappings)
            
            # Save
            if self.save_metadata(updated, metadata_file):
                self.checkpoint['mapped_documents'].append(metadata_file)
                self.checkpoint['stats']['mapped'] += 1
            else:
                self.checkpoint['stats']['failed'] += 1
            
            # Periodic checkpoint save
            if len(self.checkpoint['mapped_documents']) % 100 == 0:
                self._save_checkpoint()
        
        # Final save
        self._save_checkpoint()
        
        # Summary
        print("\n" + "="*80)
        print("=== Taxonomy Mapping Complete ===")
        print(f"✓ Mapped: {self.checkpoint['stats']['mapped']}")
        print(f"✗ Failed: {self.checkpoint['stats']['failed']}")
        print("="*80)
        print("\n📊 NEXT STEP:")
        print("Run: python simple_index_creator.py")
        print("(Or use recreate_indexes.py + simple_index_creator.py for fresh start)")
        print("="*80)


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Scalable Taxonomy Mapper')
    parser.add_argument('--reset-checkpoint', action='store_true', help='Reset checkpoint')
    
    args = parser.parse_args()
    
    if args.reset_checkpoint:
        if os.path.exists(MAPPING_CHECKPOINT_FILE):
            os.remove(MAPPING_CHECKPOINT_FILE)
            print("✓ Checkpoint reset")
    
    print("="*80)
    print("=== Scalable Taxonomy Mapper ===")
    print("="*80)
    print(f"\nBucket: {S3_BUCKET}")
    print(f"Prefix: {S3_METADATA_PREFIX}")
    
    print("\n📋 Will map 6 fields:")
    print("   1. region → Standard USAID regions")
    print("   2. country → Standard country names")
    print("   3. sectors → Standard development sectors")
    print("   4. target_beneficiaries → Standard beneficiary categories")
    print("   5. fiscal_year → FY#### format [ARRAY]")
    print("   6. document_date → ISO format (YYYY, YYYY-MM, or YYYY-MM-DD)\n")
    
    mapper = ScalableTaxonomyMapper()
    mapper.process_all_metadata()


if __name__ == "__main__":
    main()

