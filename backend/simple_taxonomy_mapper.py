#!/usr/bin/env python3
"""
Simplified Taxonomy Mapper - Map 6 fields to standardized values
1. region → Standard USAID regions
2. country → Standard country names
3. sectors → Standard development sectors
4. target_beneficiaries → Standard beneficiary categories
5. fiscal_year → Standardized format (FY2024, FY2023, etc.) [ARRAY]
6. document_date → Standardized date format (YYYY, YYYY-MM, or YYYY-MM-DD)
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

load_dotenv()

# Configuration
S3_BUCKET = os.getenv('S3_BUCKET')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')
GROQ_API_KEY = os.getenv('GROQ_API_KEY')
GROQ_MODEL = os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')

# Initialize clients
s3_client = boto3.client('s3', region_name=AWS_REGION)
groq_client = Groq(api_key=GROQ_API_KEY)

# Standard taxonomies - focused and practical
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
    'Energy',
    'Infrastructure Development',
    'Conflict Prevention & Stabilization',
    'Cross-Sectoral',
    'unknown'
]

STANDARD_BENEFICIARIES = [
    'Women',
    'Youth',
    'Children',
    'Farmers',
    'Small Businesses',
    'Rural Communities',
    'Urban Communities',
    'Refugees',
    'Internally Displaced Persons',
    'People with Disabilities',
    'Marginalized Groups',
    'General Population',
    'Local Government',
    'Civil Society Organizations',
    'Private Sector',
    'unknown'
]

# Mapping prompt template
MAPPING_PROMPT = """You are a USAID taxonomy expert. Map the discovered values to standard taxonomy values.

FIELD: {field_name}

DISCOVERED VALUES (from our data):
{discovered_values}

STANDARD VALUES (must map to these):
{standard_values}

MAPPING RULES:

For REGIONS:
- Map country names to their geographic region:
  * Kenya, Nigeria, Ghana → "Sub-Saharan Africa"
  * Egypt, Morocco, Jordan → "Middle East & North Africa"
  * India, Indonesia, Philippines → "Asia & Pacific"
  * Brazil, Mexico, Peru → "Latin America & Caribbean"
  * Ukraine, Georgia → "Europe & Eurasia"
- "East Africa", "West Africa" → "Sub-Saharan Africa"
- "South Asia", "Southeast Asia" → "Asia & Pacific"
- Documents covering multiple regions → "Multi-Regional"
- Global programs → "Global"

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

For SECTORS:
- Map to BROAD development sectors
- "Agriculture", "Food Systems", "Farming" → "Agriculture & Food Security"
- "Health", "Medical", "HIV/AIDS" → "Global Health"
- "Governance", "Democracy", "Elections" → "Democracy & Governance"
- "Infrastructure", "Roads", "Transport" → "Infrastructure Development"
- "Multiple sectors" → "Cross-Sectoral"

For BENEFICIARIES:
- Map to standard beneficiary categories
- "Female", "Women and girls" → "Women"
- "Young people", "Adolescents" → "Youth"
- "Smallholder farmers" → "Farmers"
- "SMEs", "Entrepreneurs" → "Small Businesses"
- "Vulnerable populations" → "Marginalized Groups"

For FISCAL_YEAR:
- Standardize to FY#### format
- "FY24" → "FY2024"
- "2024" → "FY2024"
- "Fiscal Year 2023" → "FY2023"
- If year is 2-digit < 50 → 20XX, else 19XX

Return ONLY JSON mapping. Each discovered value maps to ONE standard value:

{{"discovered_value_1": "standard_value_1", "discovered_value_2": "standard_value_2"}}

Examples for REGIONS:
{{"Kenya": "Sub-Saharan Africa", "Brazil": "Latin America & Caribbean", "India": "Asia & Pacific"}}

Examples for COUNTRIES:
{{"Kenya": "Kenya", "Lesotho": "Lesotho", "DRC": "Congo (Kinshasa)", "Burma": "Myanmar"}}

Examples for SECTORS:
{{"Agriculture": "Agriculture & Food Security", "Health": "Global Health"}}

Examples for FISCAL_YEAR:
{{"FY24": "FY2024", "1987": "FY1987", "FY 95": "FY1995"}}
"""


def list_metadata_files():
    """List all metadata files in S3"""
    try:
        response = s3_client.list_objects_v2(Bucket=S3_BUCKET, Prefix=S3_METADATA_PREFIX)
        if 'Contents' not in response:
            return []
        return [obj['Key'] for obj in response['Contents'] if obj['Key'].endswith('.metadata.json')]
    except Exception as e:
        print(f"Error: {e}")
        return []


def load_metadata(s3_key):
    """Load metadata from S3"""
    try:
        response = s3_client.get_object(Bucket=S3_BUCKET, Key=s3_key)
        return json.loads(response['Body'].read().decode('utf-8'))
    except Exception as e:
        return None


def discover_unique_values():
    """Discover all unique values in metadata for fields that need mapping"""
    files = list_metadata_files()
    if not files:
        return None
    
    unique_values = {
        'region': set(),
        'country': set(),
        'sectors': set(),
        'target_beneficiaries': set(),
        'fiscal_year': set()
    }
    
    print(f"Analyzing {len(files)} metadata files...")
    
    for s3_key in tqdm(files, desc="Discovering values"):
        metadata = load_metadata(s3_key)
        if not metadata:
            continue
        
        # Region (single value)
        if metadata.get('region') and metadata['region'] != 'unknown':
            unique_values['region'].add(metadata['region'])
        
        # Country (array - documents can have multiple countries)
        countries = metadata.get('country', [])
        if isinstance(countries, list):
            for c in countries:
                if c and c != 'unknown':
                    unique_values['country'].add(c)
        
        # Sectors (array)
        sectors = metadata.get('sectors', [])
        if isinstance(sectors, list):
            for s in sectors:
                if s and s != 'unknown':
                    unique_values['sectors'].add(s)
        
        # Beneficiaries (array)
        beneficiaries = metadata.get('target_beneficiaries', [])
        if isinstance(beneficiaries, list):
            for b in beneficiaries:
                if b and b != 'unknown':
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
    
    return unique_values


def create_ai_mapping(field_name, discovered_values, standard_values):
    """Use AI to create mapping from discovered to standard values"""
    print(f"\n🤖 Mapping {field_name}...")
    
    if not discovered_values:
        print(f"  No values to map")
        return {}
    
    disc_str = "\n".join([f"- {v}" for v in sorted(discovered_values)[:50]])
    std_str = "\n".join([f"- {v}" for v in standard_values])
    
    prompt = MAPPING_PROMPT.format(
        field_name=field_name,
        discovered_values=disc_str,
        standard_values=std_str
    )
    
    try:
        response = groq_client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": "You are a taxonomy expert. Return only valid JSON mapping."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=3000
        )
        
        text = response.choices[0].message.content.strip()
        
        # Extract JSON
        if '```json' in text:
            text = text.split('```json')[1].split('```')[0].strip()
        elif '```' in text:
            text = text.split('```')[1].split('```')[0].strip()
        
        mapping = json.loads(text)
        
        # Validate mapping - ensure all mapped values are in standard list
        validated = {}
        for disc, std in mapping.items():
            if std in standard_values:
                validated[disc] = std
            else:
                print(f"  ⚠ Warning: '{std}' not in standard values, mapping '{disc}' to 'unknown'")
                validated[disc] = 'unknown'
        
        print(f"  ✓ Mapped {len(validated)} values")
        return validated
    
    except Exception as e:
        print(f"  Error: {e}")
        return {}


def apply_mapping(metadata, mappings):
    """Apply mapping to metadata"""
    updated = metadata.copy()
    
    # Map region (single value)
    if 'region' in mappings and metadata.get('region'):
        original = metadata['region']
        if original in mappings['region']:
            updated['region'] = mappings['region'][original]
    
    # Map country (array - documents can have multiple countries)
    if 'country' in mappings and metadata.get('country'):
        original_countries = metadata['country']
        if isinstance(original_countries, list):
            mapped_countries = []
            for country in original_countries:
                if country in mappings['country']:
                    mapped = mappings['country'][country]
                    if mapped not in mapped_countries:  # Avoid duplicates
                        mapped_countries.append(mapped)
                else:
                    mapped_countries.append(country)
            updated['country'] = mapped_countries
    
    # Map sectors (array)
    if 'sectors' in mappings and metadata.get('sectors'):
        original_sectors = metadata['sectors']
        mapped_sectors = []
        for sector in original_sectors:
            if sector in mappings['sectors']:
                mapped = mappings['sectors'][sector]
                if mapped not in mapped_sectors:  # Avoid duplicates
                    mapped_sectors.append(mapped)
            else:
                mapped_sectors.append(sector)
        updated['sectors'] = mapped_sectors
    
    # Map beneficiaries (array)
    if 'target_beneficiaries' in mappings and metadata.get('target_beneficiaries'):
        original_beneficiaries = metadata['target_beneficiaries']
        mapped_beneficiaries = []
        for ben in original_beneficiaries:
            if ben in mappings['target_beneficiaries']:
                mapped = mappings['target_beneficiaries'][ben]
                if mapped not in mapped_beneficiaries:  # Avoid duplicates
                    mapped_beneficiaries.append(mapped)
            else:
                mapped_beneficiaries.append(ben)
        updated['target_beneficiaries'] = mapped_beneficiaries
    
    # Map fiscal year (array)
    if 'fiscal_year' in mappings and metadata.get('fiscal_year'):
        original_fiscal_years = metadata['fiscal_year']
        # Ensure it's a list
        if not isinstance(original_fiscal_years, list):
            original_fiscal_years = [original_fiscal_years]
        mapped_fiscal_years = []
        for fy in original_fiscal_years:
            if fy in mappings['fiscal_year']:
                mapped = mappings['fiscal_year'][fy]
                if mapped not in mapped_fiscal_years:  # Avoid duplicates
                    mapped_fiscal_years.append(mapped)
            else:
                # Try to standardize fiscal year with regex
                standardized = standardize_fiscal_year(fy)
                if standardized not in mapped_fiscal_years:
                    mapped_fiscal_years.append(standardized)
        updated['fiscal_year'] = mapped_fiscal_years
    
    # Standardize document date (single value)
    if metadata.get('document_date'):
        original = metadata['document_date']
        # Always standardize document date using the standardization function
        updated['document_date'] = standardize_document_date(original)
    
    return updated


def standardize_fiscal_year(fy_str):
    """Standardize fiscal year to FY#### format"""
    if not fy_str or fy_str == 'unknown':
        return 'unknown'
    
    # Already in correct format
    if re.match(r'^FY\d{4}$', fy_str):
        return fy_str
    
    # Extract 4-digit year
    match = re.search(r'(\d{4})', fy_str)
    if match:
        return f"FY{match.group(1)}"
    
    # Handle 2-digit year
    match = re.search(r'FY\s?(\d{2})', fy_str, re.IGNORECASE)
    if match:
        two_digit = int(match.group(1))
        full_year = 2000 + two_digit if two_digit < 50 else 1900 + two_digit
        return f"FY{full_year}"
    
    return 'unknown'


def standardize_document_date(date_str):
    """
    Standardize document date to ISO format or year
    Accepts various formats, standardizes to: YYYY, YYYY-MM, or YYYY-MM-DD
    """
    if not date_str or date_str == 'unknown':
        return 'unknown'
    
    # Already in ISO format (YYYY-MM-DD or YYYY-MM)
    if re.match(r'^\d{4}(-\d{2}(-\d{2})?)?$', date_str):
        return date_str
    
    # Extract YYYY-MM-DD pattern (e.g., "2024-05-15")
    match = re.search(r'(\d{4})-(\d{2})-(\d{2})', date_str)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    
    # Extract Month DD, YYYY (e.g., "March 15, 2024" or "March 2024")
    match = re.search(r'([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})', date_str)
    if match:
        month_name = match.group(1)
        day = match.group(2).zfill(2)
        year = match.group(3)
        # Convert month name to number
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
    
    # Extract Month YYYY (e.g., "March 2024")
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
    
    # Extract just year (YYYY)
    match = re.search(r'(\d{4})', date_str)
    if match:
        return match.group(1)
    
    # Handle 2-digit year (rare, but possible)
    match = re.search(r'(\d{2})', date_str)
    if match:
        two_digit = int(match.group(1))
        full_year = 2000 + two_digit if two_digit < 50 else 1900 + two_digit
        return str(full_year)
    
    return 'unknown'


def main():
    print("="*80)
    print("=== Simplified Taxonomy Mapper ===")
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
    
    # Discover unique values
    unique_values = discover_unique_values()
    if not unique_values:
        print("No metadata found. Run simple_metadata_extractor.py first.")
        return
    
    # Print discovered values
    print("\n" + "="*80)
    print("DISCOVERED VALUES")
    print("="*80)
    for field, values in sorted(unique_values.items()):
        print(f"\n{field}: {len(values)} unique")
        for v in sorted(values)[:10]:
            print(f"  - {v}")
        if len(values) > 10:
            print(f"  ... +{len(values)-10} more")
    
    # Create mappings using AI
    print("\n" + "="*80)
    print("CREATING MAPPINGS WITH AI...")
    print("="*80)
    
    all_mappings = {}
    
    # Map regions
    if unique_values['region']:
        all_mappings['region'] = create_ai_mapping(
            'region',
            list(unique_values['region']),
            STANDARD_REGIONS
        )
    
    # Map countries
    if unique_values['country']:
        all_mappings['country'] = create_ai_mapping(
            'country',
            list(unique_values['country']),
            STANDARD_COUNTRIES
        )
    
    # Map sectors
    if unique_values['sectors']:
        all_mappings['sectors'] = create_ai_mapping(
            'sectors',
            list(unique_values['sectors']),
            STANDARD_SECTORS
        )
    
    # Map beneficiaries
    if unique_values['target_beneficiaries']:
        all_mappings['target_beneficiaries'] = create_ai_mapping(
            'target_beneficiaries',
            list(unique_values['target_beneficiaries']),
            STANDARD_BENEFICIARIES
        )
    
    # Map fiscal years (expanded range to include older years)
    if unique_values['fiscal_year']:
        # Generate FY range from 1970 to 2026
        fiscal_years = [f"FY{y}" for y in range(1970, 2027)] + ['unknown']
        all_mappings['fiscal_year'] = create_ai_mapping(
            'fiscal_year',
            list(unique_values['fiscal_year']),
            fiscal_years
        )
    
    # Show sample mappings
    print("\n" + "="*80)
    print("SAMPLE MAPPINGS")
    print("="*80)
    for field, mapping in all_mappings.items():
        print(f"\n{field}:")
        for orig, std in list(mapping.items())[:5]:
            print(f"  '{orig}' → '{std}'")
        if len(mapping) > 5:
            print(f"  ... +{len(mapping)-5} more")
    
    # Save mappings
    with open('simple_taxonomy_mappings.json', 'w') as f:
        json.dump(all_mappings, f, indent=2)
    print(f"\n✓ Saved mappings to simple_taxonomy_mappings.json")
    
    # Ask to apply
    resp = input("\nApply mappings to all metadata? (yes/no): ")
    if resp.lower() in ['yes', 'y']:
        files = list_metadata_files()
        updated_count = 0
        
        for s3_key in tqdm(files, desc="Applying mappings"):
            metadata = load_metadata(s3_key)
            if not metadata:
                continue
            
            # Apply mappings
            updated = apply_mapping(metadata, all_mappings)
            
            # Save back to S3
            try:
                s3_client.put_object(
                    Bucket=S3_BUCKET,
                    Key=s3_key,
                    Body=json.dumps(updated, indent=2, ensure_ascii=False),
                    ContentType='application/json'
                )
                updated_count += 1
            except Exception as e:
                print(f"  Error updating {s3_key}: {e}")
        
        print(f"\n✓ Updated {updated_count} metadata files")
    
    print("\n" + "="*80)
    print("✅ COMPLETE!")
    print("="*80)
    print("\n📊 NEXT STEP:")
    print("Run: python simple_index_creator.py")
    print("(This will create 3 Pinecone indexes with standardized metadata)")
    print("="*80)


if __name__ == "__main__":
    main()

