#!/usr/bin/env python3
"""
Apply Perfect Taxonomy Mappings to S3
After manual review of MANUAL_REVIEW.json
"""

import os
import json
import boto3
from dotenv import load_dotenv
from tqdm import tqdm
import re

load_dotenv()

S3_BUCKET = os.getenv('S3_BUCKET')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')
AWS_REGION = os.getenv('AWS_REGION', 'us-east-1')

s3_client = boto3.client('s3', region_name=AWS_REGION)


def standardize_document_date(date_str):
    """Standardize document date"""
    if not date_str or date_str == 'unknown':
        return 'unknown'
    
    if re.match(r'^\d{4}(-\d{2}(-\d{2})?)?$', date_str):
        return date_str
    
    match = re.search(r'(\d{4})-(\d{2})-(\d{2})', date_str)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    
    match = re.search(r'([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})', date_str)
    if match:
        month_map = {
            'january': '01', 'february': '02', 'march': '03', 'april': '04',
            'may': '05', 'june': '06', 'july': '07', 'august': '08',
            'september': '09', 'october': '10', 'november': '11', 'december': '12',
            'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04',
            'jun': '06', 'jul': '07', 'aug': '08', 'sep': '09',
            'oct': '10', 'nov': '11', 'dec': '12'
        }
        month_num = month_map.get(match.group(1).lower())
        if month_num:
            return f"{match.group(3)}-{month_num}-{match.group(2).zfill(2)}"
    
    match = re.search(r'([A-Za-z]+)\s+(\d{4})', date_str)
    if match:
        month_map = {
            'january': '01', 'february': '02', 'march': '03', 'april': '04',
            'may': '05', 'june': '06', 'july': '07', 'august': '08',
            'september': '09', 'october': '10', 'november': '11', 'december': '12',
            'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04',
            'jun': '06', 'jul': '07', 'aug': '08', 'sep': '09',
            'oct': '10', 'nov': '11', 'dec': '12'
        }
        month_num = month_map.get(match.group(1).lower())
        if month_num:
            return f"{match.group(2)}-{month_num}"
    
    match = re.search(r'(\d{4})', date_str)
    if match:
        return match.group(1)
    
    return 'unknown'


def apply_mappings(mappings):
    """Apply perfect mappings to all S3 metadata"""
    print("\n📝 Applying PERFECT mappings to S3 metadata...")
    
    # List all metadata files
    paginator = s3_client.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=S3_BUCKET, Prefix=S3_METADATA_PREFIX)
    
    metadata_files = []
    for page in pages:
        if 'Contents' in page:
            for obj in page['Contents']:
                if obj['Key'].endswith('.json'):
                    metadata_files.append(obj['Key'])
    
    print(f"✓ Found {len(metadata_files)} metadata files")
    
    success = 0
    errors = 0
    
    for s3_key in tqdm(metadata_files, desc="Applying"):
        try:
            # Download
            response = s3_client.get_object(Bucket=S3_BUCKET, Key=s3_key)
            metadata = json.loads(response['Body'].read())
            
            updated = metadata.copy()
            
            # Region
            if metadata.get('region') and 'region' in mappings:
                updated['region'] = mappings['region'].get(metadata['region'], 'unknown')
            
            # Country (array)
            if metadata.get('country') and 'country' in mappings:
                if isinstance(metadata['country'], list):
                    updated['country'] = [
                        mappings['country'].get(c, 'unknown')
                        for c in metadata['country']
                        if c not in ['document_date', 'sectors', 'fiscal_year', 'region', 'unknown']
                    ]
                    if not updated['country'] or all(c == 'unknown' for c in updated['country']):
                        updated['country'] = ['unknown']
                else:
                    mapped = mappings['country'].get(metadata['country'], 'unknown')
                    updated['country'] = [mapped] if mapped != 'unknown' else ['unknown']
            
            # Sectors (array)
            if metadata.get('sectors') and 'sectors' in mappings:
                updated['sectors'] = [
                    mappings['sectors'].get(s, 'unknown')
                    for s in metadata['sectors']
                    if s != 'unknown'
                ]
                if not updated['sectors']:
                    updated['sectors'] = ['unknown']
            
            # Beneficiaries (array)
            if metadata.get('target_beneficiaries') and 'target_beneficiaries' in mappings:
                updated['target_beneficiaries'] = [
                    mappings['target_beneficiaries'].get(b, 'unknown')
                    for b in metadata['target_beneficiaries']
                    if b != 'unknown'
                ]
                if not updated['target_beneficiaries']:
                    updated['target_beneficiaries'] = ['unknown']
            
            # Fiscal year (array)
            if metadata.get('fiscal_year') and 'fiscal_year' in mappings:
                original_fiscal_years = metadata['fiscal_year']
                # Ensure it's a list
                if not isinstance(original_fiscal_years, list):
                    original_fiscal_years = [original_fiscal_years]
                
                mapped_fiscal_years = []
                for fy in original_fiscal_years:
                    if fy in mappings['fiscal_year']:
                        mapped = mappings['fiscal_year'][fy]
                        # Handle arrays (for year ranges like "1978-1983" → [FY1978, FY1979, ...])
                        if isinstance(mapped, list):
                            mapped_fiscal_years.extend(mapped)
                        else:
                            if mapped not in mapped_fiscal_years:
                                mapped_fiscal_years.append(mapped)
                    else:
                        # Keep original if not in mappings (will be standardized later)
                        if fy not in mapped_fiscal_years and fy != 'unknown':
                            mapped_fiscal_years.append(fy)
                
                # Remove duplicates and sort
                updated['fiscal_year'] = sorted(list(set(mapped_fiscal_years))) if mapped_fiscal_years else ['unknown']
            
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
            
            success += 1
            
        except Exception as e:
            errors += 1
            continue
    
    print(f"\n✓ Successfully updated: {success}")
    if errors > 0:
        print(f"⚠️  Errors: {errors}")


def main():
    print("=" * 80)
    print("=== APPLY PERFECT TAXONOMY MAPPINGS ===")
    print("=" * 80)
    print()
    
    # Load mappings
    print("📂 Loading perfect mappings...")
    with open('checkpoints/taxonomy_mappings_perfect.json', 'r') as f:
        mappings = json.load(f)
    
    print(f"✓ Loaded mappings:")
    for field, mapping in mappings.items():
        if mapping:
            print(f"   {field}: {len(mapping)} mappings")
    
    # Apply
    apply_mappings(mappings)
    
    print()
    print("=" * 80)
    print("✅ PERFECT MAPPINGS APPLIED!")
    print()
    print("📊 NEXT STEP:")
    print("Run: python simple_index_creator.py")
    print("=" * 80)


if __name__ == '__main__':
    main()

