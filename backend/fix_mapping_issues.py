#!/usr/bin/env python3
"""
Fix issues in taxonomy_mappings_perfect.json
"""

import json

print("🔧 FIXING TAXONOMY MAPPING ISSUES...")
print("=" * 80)

# Load mappings
with open('checkpoints/taxonomy_mappings_perfect.json', 'r') as f:
    mappings = json.load(f)

# Count issues
us_count = sum(1 for v in mappings['country'].values() if v == 'United States')
print(f"\n📊 Issues to fix:")
print(f"   • US states mapped to 'United States': {us_count}")

# FIX 1: Change "United States" to "unknown"
print(f"\n🔧 Fixing US states...")
fixed_count = 0
for key, value in mappings['country'].items():
    if value == 'United States':
        mappings['country'][key] = 'unknown'
        fixed_count += 1

print(f"   ✓ Fixed {fixed_count} mappings")

# Save fixed mappings
with open('checkpoints/taxonomy_mappings_perfect_fixed.json', 'w') as f:
    json.dump(mappings, f, indent=2)

print(f"\n✅ Fixed mappings saved to: checkpoints/taxonomy_mappings_perfect_fixed.json")

# Verification
us_remaining = sum(1 for v in mappings['country'].values() if v == 'United States')
print(f"\n📊 Verification:")
print(f"   • 'United States' mappings remaining: {us_remaining}")

print("\n" + "=" * 80)
print("✅ FIXES COMPLETE!")
print()
print("Next steps:")
print("1. Review: checkpoints/taxonomy_mappings_perfect_fixed.json")
print("2. Backup old: mv checkpoints/taxonomy_mappings_perfect.json checkpoints/taxonomy_mappings_perfect_OLD.json")
print("3. Use fixed: mv checkpoints/taxonomy_mappings_perfect_fixed.json checkpoints/taxonomy_mappings_perfect.json")
print("4. Apply: python apply_perfect_mappings.py")
print("=" * 80)



