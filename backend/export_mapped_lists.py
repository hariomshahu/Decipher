#!/usr/bin/env python3
"""
Export simple lists of mapped values for easy analysis
"""

import json

def main():
    with open('checkpoints/mapped_values_analysis.json', 'r') as f:
        analysis = json.load(f)
    
    summary = analysis['summary']
    
    # Export each field to a separate file
    for field in ['region', 'country', 'sectors', 'target_beneficiaries', 'fiscal_year']:
        if field not in summary:
            continue
        
        mapped_values = summary[field]['mapped_values']
        output_file = f'checkpoints/mapped_{field}.txt'
        
        with open(output_file, 'w') as f:
            f.write(f"# {field.upper().replace('_', ' ')}\n")
            f.write(f"# Total: {len(mapped_values)} unique values\n")
            f.write(f"# Coverage: {summary[field]['coverage_percent']}%\n")
            f.write(f"# Unknown: {summary[field]['unknown_count']}\n")
            f.write("\n")
            for value in sorted(mapped_values):
                f.write(f"{value}\n")
        
        print(f"✓ Exported {len(mapped_values)} values to: {output_file}")
    
    # Export non-standard values
    if 'non_standard_values' in analysis and analysis['non_standard_values']:
        with open('checkpoints/non_standard_values.txt', 'w') as f:
            f.write("# NON-STANDARD MAPPED VALUES\n")
            f.write("# (Values not in predefined standard lists)\n\n")
            
            for field, issues in analysis['non_standard_values'].items():
                f.write(f"\n## {field.upper()}\n")
                f.write(f"# Count: {issues['count']}\n\n")
                for value in sorted(issues['non_standard_values']):
                    count = summary[field]['value_counts'].get(value, 0)
                    f.write(f"{value} ({count} mappings)\n")
        
        print(f"✓ Exported non-standard values to: checkpoints/non_standard_values.txt")
    
    print("\n✅ All lists exported!")

if __name__ == "__main__":
    main()



