#!/usr/bin/env python3
"""Verify that all unique keywords from taxonomy mappings are present and aligned"""

import json
import os
from filter_extractor import STANDARD_COUNTRIES, STANDARD_SECTORS, STANDARD_BENEFICIARIES, STANDARD_REGIONS

# Load taxonomy mappings
mappings_path = 'checkpoints/taxonomy_mappings_perfect.json'
with open(mappings_path, 'r') as f:
    mappings = json.load(f)

# Get mapped standard values (what's stored in indexes after mapping)
# Handle values that might be lists or strings
def get_unique_values(mapping_dict):
    """Extract unique values from mapping dictionary, handling both strings and lists"""
    unique = set()
    for value in mapping_dict.values():
        if isinstance(value, list):
            unique.update(value)
        else:
            unique.add(value)
    return unique

mapped_standard_values = {
    'country': get_unique_values(mappings.get('country', {})),
    'sectors': get_unique_values(mappings.get('sectors', {})),
    'target_beneficiaries': get_unique_values(mappings.get('target_beneficiaries', {})),
    'region': get_unique_values(mappings.get('region', {})),
    'fiscal_year': get_unique_values(mappings.get('fiscal_year', {}))
}

print('='*80)
print('TAXONOMY MAPPINGS COVERAGE VERIFICATION')
print('='*80)

print(f'\n📊 Total Mappings Loaded:')
print(f'  - Country: {len(mappings.get("country", {})):,} mappings')
print(f'  - Sectors: {len(mappings.get("sectors", {})):,} mappings')
print(f'  - Beneficiaries: {len(mappings.get("target_beneficiaries", {})):,} mappings')
print(f'  - Regions: {len(mappings.get("region", {})):,} mappings')
print(f'  - Fiscal Years: {len(mappings.get("fiscal_year", {})):,} mappings')

print(f'\n📋 Standard Values (stored in indexes after mapping):')
print(f'  - Countries: {len(mapped_standard_values["country"])} unique standard values')
print(f'  - Sectors: {len(mapped_standard_values["sectors"])} unique standard values')
print(f'  - Beneficiaries: {len(mapped_standard_values["target_beneficiaries"])} unique standard values')
print(f'  - Regions: {len(mapped_standard_values["region"])} unique standard values')
print(f'  - Fiscal Years: {len(mapped_standard_values["fiscal_year"])} unique standard values')

# Check if filter extractor uses same standard values
print(f'\n🔍 Filter Extractor Standard Lists:')
print(f'  - Countries: {len(STANDARD_COUNTRIES)}')
print(f'  - Sectors: {len(STANDARD_SECTORS)}')
print(f'  - Beneficiaries: {len(STANDARD_BENEFICIARIES)}')
print(f'  - Regions: {len(STANDARD_REGIONS)}')

# Check alignment
print(f'\n✅ Alignment Check:')
country_match = mapped_standard_values['country'].issubset(set(STANDARD_COUNTRIES))
sector_match = mapped_standard_values['sectors'].issubset(set(STANDARD_SECTORS))
beneficiary_match = mapped_standard_values['target_beneficiaries'].issubset(set(STANDARD_BENEFICIARIES))
region_match = mapped_standard_values['region'].issubset(set(STANDARD_REGIONS))

print(f'  - Countries: {"✅ ALIGNED" if country_match else "❌ MISMATCH"}')
print(f'  - Sectors: {"✅ ALIGNED" if sector_match else "❌ MISMATCH"}')
print(f'  - Beneficiaries: {"✅ ALIGNED" if beneficiary_match else "❌ MISMATCH"}')
print(f'  - Regions: {"✅ ALIGNED" if region_match else "❌ MISMATCH"}')

# Show any mismatches
all_aligned = True
if not country_match:
    all_aligned = False
    diff = mapped_standard_values['country'] - set(STANDARD_COUNTRIES)
    print(f'\n⚠️  Countries in mappings but NOT in STANDARD_COUNTRIES ({len(diff)} values):')
    print(f'   Examples: {list(diff)[:10]}')

if not sector_match:
    all_aligned = False
    diff = mapped_standard_values['sectors'] - set(STANDARD_SECTORS)
    print(f'\n⚠️  Sectors in mappings but NOT in STANDARD_SECTORS ({len(diff)} values):')
    print(f'   Examples: {list(diff)[:10]}')

if not beneficiary_match:
    all_aligned = False
    diff = mapped_standard_values['target_beneficiaries'] - set(STANDARD_BENEFICIARIES)
    print(f'\n⚠️  Beneficiaries in mappings but NOT in STANDARD_BENEFICIARIES ({len(diff)} values):')
    print(f'   Examples: {list(diff)[:10]}')

if not region_match:
    all_aligned = False
    diff = mapped_standard_values['region'] - set(STANDARD_REGIONS)
    print(f'\n⚠️  Regions in mappings but NOT in STANDARD_REGIONS ({len(diff)} values):')
    print(f'   Examples: {list(diff)[:10]}')

print('\n' + '='*80)
if all_aligned:
    print('✅ SUCCESS: All unique keywords from taxonomy mappings are present in filter extractor!')
    print('   Filter extraction will work correctly with stored metadata.')
else:
    print('⚠️  WARNING: Some mapped values are not in filter extractor standard lists.')
    print('   Consider updating STANDARD_* lists in filter_extractor.py')
print('='*80)

