#!/usr/bin/env python3
"""
Update metadata statistics - can be run periodically to refresh stats
"""

import sys
from process_metadata_stats import main

if __name__ == '__main__':
    print("🔄 Updating metadata statistics...")
    main()
    print("✅ Update complete!")







