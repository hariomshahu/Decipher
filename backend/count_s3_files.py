#!/usr/bin/env python3
"""
Count files in S3 bucket or subfolder
Provides file count, total size, and file type breakdown

Usage:
    python count_s3_files.py                                    # Count all docs in default bucket
    python count_s3_files.py --prefix metadata/                 # Count metadata files
    python count_s3_files.py --bucket my-bucket                 # Count in different bucket
    python count_s3_files.py --bucket my-bucket --prefix docs/  # Count in specific subfolder
    python count_s3_files.py --detailed                         # Show file type breakdown
"""

import boto3
import argparse
import sys
from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Tuple
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Default configuration
DEFAULT_BUCKET = os.getenv('S3_BUCKET_NAME', 'usaid-processed-files')


class S3FileCounter:
    """Count and analyze files in S3 bucket"""
    
    def __init__(self, bucket_name: str):
        self.bucket_name = bucket_name
        self.s3_client = boto3.client('s3')
        
    def count_files(self, prefix: str = '', detailed: bool = False) -> Dict:
        """
        Count files in bucket with optional prefix
        
        Args:
            prefix: S3 prefix (folder path)
            detailed: If True, provide file type breakdown
            
        Returns:
            Dict with count statistics
        """
        print(f"\n🔍 Scanning S3 bucket: {self.bucket_name}")
        if prefix:
            print(f"   Prefix: {prefix}")
        print()
        
        total_count = 0
        total_size = 0
        file_types = defaultdict(int)
        size_by_type = defaultdict(int)
        latest_modified = None
        earliest_modified = None
        
        # Use paginator to handle large numbers of files
        paginator = self.s3_client.get_paginator('list_objects_v2')
        
        try:
            page_iterator = paginator.paginate(
                Bucket=self.bucket_name,
                Prefix=prefix
            )
            
            print("⏳ Counting files...", end='', flush=True)
            
            for page in page_iterator:
                if 'Contents' not in page:
                    continue
                    
                for obj in page['Contents']:
                    # Skip folders (keys ending with /)
                    if obj['Key'].endswith('/'):
                        continue
                    
                    total_count += 1
                    total_size += obj['Size']
                    
                    # Track modification dates
                    modified = obj['LastModified']
                    if latest_modified is None or modified > latest_modified:
                        latest_modified = modified
                    if earliest_modified is None or modified < earliest_modified:
                        earliest_modified = modified
                    
                    # Track file types if detailed
                    if detailed:
                        file_ext = self._get_file_extension(obj['Key'])
                        file_types[file_ext] += 1
                        size_by_type[file_ext] += obj['Size']
                    
                    # Progress indicator
                    if total_count % 1000 == 0:
                        print(f"\r⏳ Counting files... {total_count:,}", end='', flush=True)
            
            print(f"\r✓ Counted {total_count:,} files" + " " * 20)
            
        except Exception as e:
            print(f"\n❌ Error: {e}")
            sys.exit(1)
        
        return {
            'total_count': total_count,
            'total_size': total_size,
            'file_types': dict(file_types),
            'size_by_type': dict(size_by_type),
            'latest_modified': latest_modified,
            'earliest_modified': earliest_modified
        }
    
    def _get_file_extension(self, key: str) -> str:
        """Extract file extension from S3 key"""
        if '.' not in key:
            return 'no_extension'
        return key.rsplit('.', 1)[-1].lower()
    
    @staticmethod
    def format_size(size_bytes: int) -> str:
        """Format bytes to human-readable size"""
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size_bytes < 1024.0:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024.0
        return f"{size_bytes:.2f} PB"
    
    def print_results(self, stats: Dict, detailed: bool = False):
        """Print formatted results"""
        print("\n" + "=" * 80)
        print("📊 S3 FILE COUNT RESULTS")
        print("=" * 80)
        print()
        
        # Basic stats
        print(f"📁 Bucket:        {self.bucket_name}")
        print(f"📄 Total Files:   {stats['total_count']:,}")
        print(f"💾 Total Size:    {self.format_size(stats['total_size'])}")
        
        if stats['total_count'] > 0:
            avg_size = stats['total_size'] / stats['total_count']
            print(f"📊 Average Size:  {self.format_size(avg_size)}")
            
            # Dates
            if stats['earliest_modified']:
                print(f"\n📅 Date Range:")
                print(f"   Earliest:      {stats['earliest_modified'].strftime('%Y-%m-%d %H:%M:%S')}")
                print(f"   Latest:        {stats['latest_modified'].strftime('%Y-%m-%d %H:%M:%S')}")
        
        # Detailed breakdown
        if detailed and stats['file_types']:
            print("\n" + "-" * 80)
            print("📂 FILE TYPE BREAKDOWN")
            print("-" * 80)
            print()
            
            # Sort by count (descending)
            sorted_types = sorted(
                stats['file_types'].items(),
                key=lambda x: x[1],
                reverse=True
            )
            
            print(f"{'Extension':<15} {'Count':>12} {'Percentage':>12} {'Total Size':>15}")
            print("-" * 80)
            
            for ext, count in sorted_types:
                percentage = (count / stats['total_count']) * 100
                size = stats['size_by_type'][ext]
                print(f"{ext:<15} {count:>12,} {percentage:>11.1f}% {self.format_size(size):>15}")
        
        print()
        print("=" * 80)


def main():
    parser = argparse.ArgumentParser(
        description='Count files in S3 bucket or subfolder',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Count all documents in default bucket
  python count_s3_files.py
  
  # Count metadata files
  python count_s3_files.py --prefix metadata/
  
  # Count in different bucket
  python count_s3_files.py --bucket my-other-bucket
  
  # Count with detailed file type breakdown
  python count_s3_files.py --prefix docs/ --detailed
  
  # Count both docs and metadata
  python count_s3_files.py --prefix docs/ && python count_s3_files.py --prefix metadata/
        """
    )
    
    parser.add_argument(
        '--bucket',
        type=str,
        default=DEFAULT_BUCKET,
        help=f'S3 bucket name (default: {DEFAULT_BUCKET})'
    )
    
    parser.add_argument(
        '--prefix',
        type=str,
        default='',
        help='S3 prefix/subfolder (e.g., "docs/", "metadata/")'
    )
    
    parser.add_argument(
        '--detailed',
        action='store_true',
        help='Show detailed file type breakdown'
    )
    
    args = parser.parse_args()
    
    # Initialize counter
    counter = S3FileCounter(args.bucket)
    
    # Count files
    stats = counter.count_files(prefix=args.prefix, detailed=args.detailed)
    
    # Print results
    counter.print_results(stats, detailed=args.detailed)
    
    # Suggestions
    if stats['total_count'] == 0:
        print("💡 TIP: The bucket/prefix appears empty. Check:")
        print("   • Bucket name is correct")
        print("   • Prefix path is correct (should end with /)")
        print("   • AWS credentials have proper permissions")
    else:
        print("💡 TIP: Use --detailed flag to see file type breakdown")
        if args.prefix:
            print(f"   • To count entire bucket: python count_s3_files.py --bucket {args.bucket}")
        else:
            print(f"   • To count subfolders: python count_s3_files.py --prefix docs/")


if __name__ == '__main__':
    main()



