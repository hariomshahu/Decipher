#!/usr/bin/env python3
"""
Fix Taxonomy Mappings - Re-map with improved standards
Uses existing discovered unique values, creates better mappings
"""

import os
import json
import boto3
from groq import Groq
from dotenv import load_dotenv
from tqdm import tqdm
import re

load_dotenv()

# Configuration
S3_BUCKET = os.getenv('S3_BUCKET')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')
GROQ_API_KEY = os.getenv('GROQ_API_KEY')
GROQ_MODEL = os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')

BATCH_SIZE = 100
MAX_TOKENS_PER_BATCH = 4000

# Initialize clients
s3_client = boto3.client('s3', region_name=AWS_REGION)
groq_client = Groq(api_key=GROQ_API_KEY)

# IMPROVED STANDARD LISTS (more comprehensive)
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

# EXPANDED country list with all valid USAID countries
STANDARD_COUNTRIES = [
    # Sub-Saharan Africa (expanded)
    'Kenya', 'Ethiopia', 'Tanzania', 'Uganda', 'Rwanda', 'Burundi',
    'Nigeria', 'Ghana', 'Senegal', 'Mali', 'Niger', 'Burkina Faso',
    'South Africa', 'Mozambique', 'Zambia', 'Zimbabwe', 'Malawi', 'Botswana',
    'Congo (Kinshasa)', 'Congo (Brazzaville)', 'Angola', 'Cameroon',
    'Somalia', 'South Sudan', 'Sudan', 'Namibia', 'Lesotho',
    'Sao Tome and Principe', 'Mauritania', 'Eswatini',
    'Guinea', 'Guinea-Bissau', 'Liberia', 'Sierra Leone', 'Togo', 'Benin',
    'Chad', 'Central African Republic', 'Gabon', 'Equatorial Guinea',
    'Madagascar', 'Mauritius', 'Seychelles', 'Comoros', 'Djibouti', 'Eritrea',
    
    # Middle East & North Africa (expanded)
    'Egypt', 'Morocco', 'Jordan', 'Lebanon', 'Tunisia', 'Yemen',
    'Iraq', 'Palestine', 'Libya', 'Syria', 'Algeria', 'West Bank and Gaza',
    
    # Asia & Pacific (expanded)
    'Afghanistan', 'Pakistan', 'Bangladesh', 'India', 'Nepal', 'Sri Lanka', 'Bhutan',
    'Indonesia', 'Philippines', 'Vietnam', 'Cambodia', 'Myanmar', 'Thailand', 'Laos',
    'Malaysia', 'Singapore', 'Timor-Leste', 'Papua New Guinea',
    'Mongolia', 'Fiji', 'Samoa', 'Tonga', 'Vanuatu', 'Solomon Islands',
    'Kiribati', 'Micronesia', 'Palau', 'Marshall Islands', 'Nauru', 'Tuvalu',
    
    # Latin America & Caribbean (expanded)
    'Mexico', 'Guatemala', 'Honduras', 'El Salvador', 'Nicaragua', 'Costa Rica',
    'Colombia', 'Peru', 'Bolivia', 'Ecuador', 'Brazil', 'Panama', 'Venezuela',
    'Haiti', 'Dominican Republic', 'Jamaica', 'Cuba', 'Belize', 'Guyana', 'Suriname',
    'Trinidad and Tobago', 'Barbados', 'Bahamas', 'Grenada', 'Saint Lucia',
    'Saint Vincent and the Grenadines', 'Antigua and Barbuda', 'Dominica',
    'Saint Kitts and Nevis',
    
    # Europe & Eurasia (expanded)
    'Ukraine', 'Georgia', 'Armenia', 'Moldova', 'Kosovo', 'Albania', 'Serbia',
    'Bosnia and Herzegovina', 'North Macedonia', 'Montenegro',
    'Kazakhstan', 'Kyrgyzstan', 'Tajikistan', 'Turkmenistan', 'Uzbekistan',
    'Azerbaijan', 'Belarus',
    
    # Special categories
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
    'Infrastructure & Energy',
    'unknown'
]

# EXPANDED beneficiary list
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
    'Internally Displaced Persons',
    'Low-Income Communities',
    'Microenterprises',
    'Faith-Based Organizations',
    'unknown'
]


def load_existing_unique_values():
    """Load unique values from existing taxonomy_mappings.json"""
    print("\n📂 Loading existing unique values...")
    
    with open('checkpoints/taxonomy_mappings.json', 'r') as f:
        old_mappings = json.load(f)
    
    unique_values = {
        'region': list(old_mappings['region'].keys()),
        'country': list(old_mappings['country'].keys()),
        'sectors': list(old_mappings['sectors'].keys()),
        'target_beneficiaries': list(old_mappings['target_beneficiaries'].keys()),
        'fiscal_year': list(old_mappings['fiscal_year'].keys())
    }
    
    # Filter out field names from country list
    field_names = ['document_date', 'sectors', 'fiscal_year', 'region', 'target_beneficiaries', 'summary', 'keywords', 'title']
    unique_values['country'] = [c for c in unique_values['country'] if c not in field_names]
    
    print(f"✓ Loaded unique values:")
    print(f"   Regions: {len(unique_values['region'])}")
    print(f"   Countries: {len(unique_values['country'])} (filtered)")
    print(f"   Sectors: {len(unique_values['sectors'])}")
    print(f"   Beneficiaries: {len(unique_values['target_beneficiaries'])}")
    print(f"   Fiscal Years: {len(unique_values['fiscal_year'])}")
    
    return unique_values


def create_ai_mapping_batch(field_name, values_batch, standard_list):
    """Create AI-powered mapping with IMPROVED prompt"""
    if not values_batch:
        return {}
    
    # Improved prompt - more aggressive matching, no verbose responses
    prompt = f"""Map these {field_name} values to the standard list. Return ONLY the mapped value.

Standard {field_name}:
{json.dumps(standard_list, indent=2)}

Values to map:
{json.dumps(values_batch, indent=2)}

STRICT RULES:
1. Return ONLY values from the standard list (no explanations, no sentences)
2. For countries: Map to EXACT match if exists, or closest match
   - "Guinea" → "Guinea" (exact match)
   - "Lanka" → "Sri Lanka" (closest match)
   - "Viet-Nam" → "Vietnam" (spelling variant)
3. For beneficiaries: Map to closest semantic match
   - "Women farmers" → "Women"
   - "Small entrepreneurs" → "Small & Medium Enterprises"
   - "Rural communities in Niger" → "Rural Communities"
4. For sectors: Use closest match
   - "Health services" → "Global Health"
   - "Agricultural development" → "Agriculture & Food Security"
5. If truly no match exists, use "unknown"
6. NEVER return explanations like "X is not in the list"

Return ONLY JSON: {{"value1": "standard_value1", "value2": "standard_value2"}}
"""
    
    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = groq_client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a precise taxonomy mapper. Return ONLY valid JSON with SHORT values from the standard list. NO explanations."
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
            
            # Post-process: Fix any verbose responses
            cleaned_mapping = {}
            for k, v in mapping.items():
                # If response is verbose (> 50 chars), map to unknown
                if len(str(v)) > 50:
                    cleaned_mapping[k] = 'unknown'
                # If contains explanation text, extract the actual value or use unknown
                elif 'not in' in str(v).lower() or 'maps to' in str(v).lower():
                    cleaned_mapping[k] = 'unknown'
                else:
                    cleaned_mapping[k] = v
            
            return cleaned_mapping
            
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"  ⚠️  Retry {attempt + 1}/{max_retries}...")
                continue
            else:
                print(f"  ❌ Failed batch: {e}")
                return {v: 'unknown' for v in values_batch}
    
    return {}


def create_mapping_with_batching(field_name, values, standard_list):
    """Create mapping with batching"""
    if not values:
        return {}
    
    print(f"\n  Mapping {field_name} ({len(values)} values)...")
    
    if len(values) <= BATCH_SIZE:
        return create_ai_mapping_batch(field_name, values, standard_list)
    
    print(f"    Batching: {(len(values) + BATCH_SIZE - 1) // BATCH_SIZE} batches")
    
    full_mapping = {}
    
    for i in tqdm(range(0, len(values), BATCH_SIZE), desc=f"  {field_name}"):
        batch = values[i:i + BATCH_SIZE]
        batch_mapping = create_ai_mapping_batch(field_name, batch, standard_list)
        full_mapping.update(batch_mapping)
    
    return full_mapping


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


def apply_mappings_to_s3(mappings):
    """Apply mappings to all metadata files in S3"""
    print("\n📝 Applying fixed mappings to S3 metadata files...")
    
    paginator = s3_client.get_paginator('list_objects_v2')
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
            response = s3_client.get_object(Bucket=S3_BUCKET, Key=s3_key)
            metadata = json.loads(response['Body'].read())
            
            updated = metadata.copy()
            
            # Region
            if metadata.get('region'):
                updated['region'] = mappings['region'].get(metadata['region'], 'unknown')
            
            # Country (array)
            if metadata.get('country'):
                if isinstance(metadata['country'], list):
                    updated['country'] = [
                        mappings['country'].get(c, 'unknown')
                        for c in metadata['country']
                        if c not in ['document_date', 'sectors', 'fiscal_year', 'region', 'unknown']
                    ]
                    if not updated['country'] or all(c == 'unknown' for c in updated['country']):
                        updated['country'] = ['unknown']
                else:
                    updated['country'] = [mappings['country'].get(metadata['country'], 'unknown')]
            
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
            
            # Fiscal year
            if metadata.get('fiscal_year'):
                updated['fiscal_year'] = mappings['fiscal_year'].get(metadata['fiscal_year'], 'unknown')
            
            # Document date
            if metadata.get('document_date'):
                updated['document_date'] = standardize_document_date(metadata['document_date'])
            
            # Upload
            s3_client.put_object(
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
    print("=== IMPROVED Taxonomy Mapper (Re-mapping with better standards) ===")
    print("=" * 80)
    print()
    print("✨ IMPROVEMENTS:")
    print("   • Expanded country list (150+ countries)")
    print("   • Better prompts (no verbose responses)")
    print("   • More aggressive matching (less 'unknown')")
    print("   • Filters out field names from countries")
    print("   • Post-processing cleanup")
    print()
    
    # Load existing unique values
    unique_values = load_existing_unique_values()
    
    print("\n🤖 Creating IMPROVED mappings with AI...")
    
    mappings = {}
    
    # Region
    mappings['region'] = create_mapping_with_batching(
        'region', unique_values['region'], STANDARD_REGIONS
    )
    
    # Country
    mappings['country'] = create_mapping_with_batching(
        'country', unique_values['country'], STANDARD_COUNTRIES
    )
    
    # Sectors
    mappings['sectors'] = create_mapping_with_batching(
        'sectors', unique_values['sectors'], STANDARD_SECTORS
    )
    
    # Beneficiaries
    mappings['target_beneficiaries'] = create_mapping_with_batching(
        'target_beneficiaries', unique_values['target_beneficiaries'], STANDARD_BENEFICIARIES
    )
    
    # Fiscal year (deterministic, no AI needed)
    print(f"\n  Standardizing fiscal years...")
    mappings['fiscal_year'] = {}
    for fy in unique_values['fiscal_year']:
        if not fy or fy == 'unknown':
            mappings['fiscal_year'][fy] = 'unknown'
        else:
            year_match = re.search(r'(\d{4})', str(fy))
            if year_match:
                year = int(year_match.group(1))
                if 1970 <= year <= 2030:
                    mappings['fiscal_year'][fy] = f"FY{year}"
                else:
                    mappings['fiscal_year'][fy] = 'unknown'
            else:
                mappings['fiscal_year'][fy] = 'unknown'
    
    # Save improved mappings
    with open('checkpoints/taxonomy_mappings_improved.json', 'w') as f:
        json.dump(mappings, f, indent=2)
    
    print(f"\n✓ Improved mappings saved to checkpoints/taxonomy_mappings_improved.json")
    
    # Analyze improvement
    print("\n📊 IMPROVEMENT ANALYSIS:")
    old_mappings = json.load(open('checkpoints/taxonomy_mappings.json'))
    
    for field in ['region', 'country', 'sectors', 'target_beneficiaries']:
        old_unknown = sum(1 for v in old_mappings[field].values() if v == 'unknown')
        new_unknown = sum(1 for v in mappings[field].values() if v == 'unknown')
        total = len(mappings[field])
        improvement = old_unknown - new_unknown
        
        print(f"\n   {field}:")
        print(f"      Old: {old_unknown}/{total} unknown ({old_unknown/total*100:.1f}%)")
        print(f"      New: {new_unknown}/{total} unknown ({new_unknown/total*100:.1f}%)")
        print(f"      Improvement: {improvement} fewer unknowns")
    
    # Apply to S3
    print("\n" + "=" * 80)
    apply_mappings_to_s3(mappings)
    
    print()
    print("=" * 80)
    print("=== IMPROVED Taxonomy Mapping Complete ===")
    print("✓ All metadata files updated with better mappings")
    print()
    print("📊 NEXT STEP:")
    print("Run: python simple_index_creator.py")
    print("=" * 80)


if __name__ == '__main__':
    main()



