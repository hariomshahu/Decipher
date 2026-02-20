#!/usr/bin/env python3
"""
Process metadata files from S3 and generate statistics
Stores aggregated stats in S3 for visualization
"""

import os
import json
import boto3
from collections import Counter, defaultdict
from datetime import datetime
from typing import Dict, List, Any
from dotenv import load_dotenv
from tqdm import tqdm
import re

load_dotenv()

# Configuration
S3_BUCKET = os.getenv('S3_BUCKET', 'usaid-processed-files')
S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')
S3_STATS_KEY = 'metadata/stats/aggregated_stats.json'
AWS_REGION = os.getenv('AWS_REGION', 'eu-north-1')

# Initialize S3 client
s3_client = boto3.client('s3', region_name=AWS_REGION)


def extract_year(date_str: str) -> int:
    """Extract year from date string"""
    if not date_str:
        return None
    # Try to extract 4-digit year
    year_match = re.search(r'\b(19|20)\d{2}\b', str(date_str))
    if year_match:
        return int(year_match.group())
    return None


def extract_fiscal_year(fy_str: str) -> int:
    """Extract year from fiscal year string"""
    if not fy_str:
        return None
    # Try to extract 4-digit year
    year_match = re.search(r'\b(19|20)\d{2}\b', str(fy_str))
    if year_match:
        return int(year_match.group())
    return None


def process_metadata_files() -> Dict[str, Any]:
    """Process all metadata files and generate statistics"""
    print("📊 Processing metadata files from S3...")
    
    # Initialize statistics containers
    stats = {
        'generated_at': datetime.now().isoformat(),
        'total_documents': 0,
        'fields': {
            'region': {'counts': Counter(), 'total': 0, 'null_count': 0},
            'country': {'counts': Counter(), 'total': 0, 'null_count': 0, 'unique_countries': set()},
            'sectors': {'counts': Counter(), 'total': 0, 'null_count': 0, 'unique_sectors': set()},
            'target_beneficiaries': {'counts': Counter(), 'total': 0, 'null_count': 0, 'unique_beneficiaries': set()},
            'fiscal_year': {'counts': Counter(), 'total': 0, 'null_count': 0, 'year_distribution': Counter()},
            'document_date': {'counts': Counter(), 'total': 0, 'null_count': 0, 'year_distribution': Counter()},
        },
        'temporal': {
            'fiscal_years': Counter(),
            'document_years': Counter(),
            'decade_distribution': Counter()
        },
        'geographic': {
            'regions': Counter(),
            'countries': Counter(),
            'top_countries': [],
            'top_regions': []
        },
        'sectors': {
            'all_sectors': Counter(),
            'top_sectors': []
        },
        'beneficiaries': {
            'all_beneficiaries': Counter(),
            'top_beneficiaries': []
        }
    }
    
    # List all metadata files
    paginator = s3_client.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=S3_BUCKET, Prefix=S3_METADATA_PREFIX)
    
    metadata_files = []
    for page in pages:
        if 'Contents' in page:
            for obj in page['Contents']:
                if obj['Key'].endswith('.metadata.json'):
                    metadata_files.append(obj['Key'])
    
    print(f"Found {len(metadata_files)} metadata files")
    
    # Process each metadata file
    for metadata_key in tqdm(metadata_files, desc="Processing metadata"):
        try:
            response = s3_client.get_object(Bucket=S3_BUCKET, Key=metadata_key)
            metadata = json.loads(response['Body'].read().decode('utf-8'))
            
            stats['total_documents'] += 1
            
            # Process region
            region = metadata.get('region')
            if region:
                stats['fields']['region']['counts'][region] += 1
                stats['fields']['region']['total'] += 1
                stats['geographic']['regions'][region] += 1
            else:
                stats['fields']['region']['null_count'] += 1
            
            # Process countries (array)
            countries = metadata.get('country', [])
            if countries and isinstance(countries, list):
                for country in countries:
                    if country:
                        stats['fields']['country']['counts'][country] += 1
                        stats['fields']['country']['unique_countries'].add(country)
                        stats['geographic']['countries'][country] += 1
                stats['fields']['country']['total'] += len(countries)
            else:
                stats['fields']['country']['null_count'] += 1
            
            # Process sectors (array)
            sectors = metadata.get('sectors', [])
            if sectors and isinstance(sectors, list):
                for sector in sectors:
                    if sector:
                        stats['fields']['sectors']['counts'][sector] += 1
                        stats['fields']['sectors']['unique_sectors'].add(sector)
                        stats['sectors']['all_sectors'][sector] += 1
                stats['fields']['sectors']['total'] += len(sectors)
            else:
                stats['fields']['sectors']['null_count'] += 1
            
            # Process target beneficiaries (array)
            beneficiaries = metadata.get('target_beneficiaries', [])
            if beneficiaries and isinstance(beneficiaries, list):
                for beneficiary in beneficiaries:
                    if beneficiary:
                        stats['fields']['target_beneficiaries']['counts'][beneficiary] += 1
                        stats['fields']['target_beneficiaries']['unique_beneficiaries'].add(beneficiary)
                        stats['beneficiaries']['all_beneficiaries'][beneficiary] += 1
                stats['fields']['target_beneficiaries']['total'] += len(beneficiaries)
            else:
                stats['fields']['target_beneficiaries']['null_count'] += 1
            
            # Process fiscal year
            fiscal_years = metadata.get('fiscal_year', [])
            if fiscal_years:
                if isinstance(fiscal_years, list):
                    for fy in fiscal_years:
                        if fy:
                            stats['fields']['fiscal_year']['counts'][str(fy)] += 1
                            year = extract_fiscal_year(str(fy))
                            if year:
                                stats['fields']['fiscal_year']['year_distribution'][year] += 1
                                stats['temporal']['fiscal_years'][year] += 1
                                # Decade distribution
                                decade = (year // 10) * 10
                                stats['temporal']['decade_distribution'][f"{decade}s"] += 1
                else:
                    # Single value
                    fy = str(fiscal_years)
                    stats['fields']['fiscal_year']['counts'][fy] += 1
                    year = extract_fiscal_year(fy)
                    if year:
                        stats['fields']['fiscal_year']['year_distribution'][year] += 1
                        stats['temporal']['fiscal_years'][year] += 1
                        decade = (year // 10) * 10
                        stats['temporal']['decade_distribution'][f"{decade}s"] += 1
                stats['fields']['fiscal_year']['total'] += 1
            else:
                stats['fields']['fiscal_year']['null_count'] += 1
            
            # Process document date
            doc_date = metadata.get('document_date')
            if doc_date:
                stats['fields']['document_date']['counts'][str(doc_date)] += 1
                year = extract_year(str(doc_date))
                if year:
                    stats['fields']['document_date']['year_distribution'][year] += 1
                    stats['temporal']['document_years'][year] += 1
                    decade = (year // 10) * 10
                    stats['temporal']['decade_distribution'][f"{decade}s"] += 1
                stats['fields']['document_date']['total'] += 1
            else:
                stats['fields']['document_date']['null_count'] += 1
                
        except Exception as e:
            print(f"Error processing {metadata_key}: {e}")
            continue
    
    # Convert sets to lists for JSON serialization
    stats['fields']['country']['unique_countries'] = len(stats['fields']['country']['unique_countries'])
    stats['fields']['sectors']['unique_sectors'] = len(stats['fields']['sectors']['unique_sectors'])
    stats['fields']['target_beneficiaries']['unique_beneficiaries'] = len(stats['fields']['target_beneficiaries']['unique_beneficiaries'])
    
    # Convert Counters to dicts and get top items
    stats['fields']['region']['counts'] = dict(stats['fields']['region']['counts'].most_common(20))
    stats['fields']['country']['counts'] = dict(stats['fields']['country']['counts'].most_common(50))
    stats['fields']['sectors']['counts'] = dict(stats['fields']['sectors']['counts'].most_common(30))
    stats['fields']['target_beneficiaries']['counts'] = dict(stats['fields']['target_beneficiaries']['counts'].most_common(30))
    stats['fields']['fiscal_year']['counts'] = dict(stats['fields']['fiscal_year']['counts'].most_common(20))
    stats['fields']['fiscal_year']['year_distribution'] = dict(sorted(stats['fields']['fiscal_year']['year_distribution'].items()))
    stats['fields']['document_date']['counts'] = dict(stats['fields']['document_date']['counts'].most_common(20))
    stats['fields']['document_date']['year_distribution'] = dict(sorted(stats['fields']['document_date']['year_distribution'].items()))
    
    # Top items
    stats['geographic']['top_countries'] = [{'name': k, 'count': v} for k, v in stats['geographic']['countries'].most_common(20)]
    stats['geographic']['top_regions'] = [{'name': k, 'count': v} for k, v in stats['geographic']['regions'].most_common(15)]
    stats['sectors']['top_sectors'] = [{'name': k, 'count': v} for k, v in stats['sectors']['all_sectors'].most_common(20)]
    stats['beneficiaries']['top_beneficiaries'] = [{'name': k, 'count': v} for k, v in stats['beneficiaries']['all_beneficiaries'].most_common(20)]
    
    # Convert temporal counters
    stats['temporal']['fiscal_years'] = dict(sorted(stats['temporal']['fiscal_years'].items()))
    stats['temporal']['document_years'] = dict(sorted(stats['temporal']['document_years'].items()))
    stats['temporal']['decade_distribution'] = dict(stats['temporal']['decade_distribution'])
    
    # Convert geographic counters
    stats['geographic']['regions'] = dict(stats['geographic']['regions'])
    stats['geographic']['countries'] = dict(stats['geographic']['countries'])
    
    # Convert sector and beneficiary counters
    stats['sectors']['all_sectors'] = dict(stats['sectors']['all_sectors'])
    stats['beneficiaries']['all_beneficiaries'] = dict(stats['beneficiaries']['all_beneficiaries'])
    
    return stats


def upload_stats_to_s3(stats: Dict[str, Any]):
    """Upload statistics to S3"""
    print(f"\n📤 Uploading stats to S3: s3://{S3_BUCKET}/{S3_STATS_KEY}")
    
    stats_json = json.dumps(stats, indent=2)
    
    s3_client.put_object(
        Bucket=S3_BUCKET,
        Key=S3_STATS_KEY,
        Body=stats_json.encode('utf-8'),
        ContentType='application/json'
    )
    
    print("✅ Stats uploaded successfully!")


def main():
    """Main function"""
    print("=" * 60)
    print("📊 Metadata Statistics Processor")
    print("=" * 60)
    
    # Process metadata files
    stats = process_metadata_files()
    
    # Print summary
    print("\n" + "=" * 60)
    print("📈 Statistics Summary")
    print("=" * 60)
    print(f"Total Documents: {stats['total_documents']:,}")
    print(f"Unique Countries: {stats['fields']['country']['unique_countries']}")
    print(f"Unique Sectors: {stats['fields']['sectors']['unique_sectors']}")
    print(f"Unique Beneficiaries: {stats['fields']['target_beneficiaries']['unique_beneficiaries']}")
    print(f"\nTop 5 Regions:")
    for region in stats['geographic']['top_regions'][:5]:
        print(f"  - {region['name']}: {region['count']}")
    print(f"\nTop 5 Countries:")
    for country in stats['geographic']['top_countries'][:5]:
        print(f"  - {country['name']}: {country['count']}")
    print(f"\nTop 5 Sectors:")
    for sector in stats['sectors']['top_sectors'][:5]:
        print(f"  - {sector['name']}: {sector['count']}")
    
    # Upload to S3
    upload_stats_to_s3(stats)
    
    print("\n✅ Processing complete!")


if __name__ == '__main__':
    main()







