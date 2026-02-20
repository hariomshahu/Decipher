#!/usr/bin/env python3
"""
Show Mapped Values - Display all unique mapped values in a clean format
"""

import json

def main():
    with open('checkpoints/mapped_values_analysis.json', 'r') as f:
        analysis = json.load(f)
    
    summary = analysis['summary']
    
    print("="*80)
    print("UNIQUE MAPPED VALUES BY FIELD")
    print("="*80)
    
    for field in ['region', 'country', 'sectors', 'target_beneficiaries', 'fiscal_year']:
        if field not in summary:
            continue
        
        data = summary[field]
        mapped_values = data['mapped_values']
        
        print(f"\n{'='*80}")
        print(f"{field.upper().replace('_', ' ')}")
        print(f"{'='*80}")
        print(f"Total: {len(mapped_values)} unique values")
        print(f"Coverage: {data['coverage_percent']}%")
        print(f"Unknown: {data['unknown_count']}")
        print(f"\nValues:")
        print("-" * 80)
        
        # Print in columns for readability
        if field == 'fiscal_year':
            # For fiscal year, show in a more compact format
            for i in range(0, len(mapped_values), 10):
                chunk = mapped_values[i:i+10]
                print("   " + ", ".join(chunk))
        else:
            for i, value in enumerate(mapped_values, 1):
                count = data['value_counts'].get(value, 0)
                print(f"   {i:3}. {value} ({count} mappings)")
    
    # Show non-standard values
    if 'non_standard_values' in analysis and analysis['non_standard_values']:
        print(f"\n{'='*80}")
        print("NON-STANDARD VALUES (not in predefined lists)")
        print(f"{'='*80}")
        
        for field, issues in analysis['non_standard_values'].items():
            print(f"\n{field.upper()}:")
            for value in issues['non_standard_values']:
                count = summary[field]['value_counts'].get(value, 0)
                print(f"   • {value} ({count} mappings)")
    
    print("\n" + "="*80)
    print("💾 Full details in: checkpoints/mapped_values_analysis.json")
    print("="*80)

if __name__ == "__main__":
    main()



