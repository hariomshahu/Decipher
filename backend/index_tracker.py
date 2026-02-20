#!/usr/bin/env python3
"""
Index Tracker - Manages tracking of processed documents in S3
"""

import boto3
import json
import os
from datetime import datetime
from typing import Set, Dict, List
from dotenv import load_dotenv

load_dotenv()

# Configuration
S3_BUCKET = os.getenv('S3_BUCKET')
S3_TRACKER_KEY = os.getenv('S3_TRACKER_KEY', 'index_tracker/processed_files.json')

# Initialize S3 client
s3_client = boto3.client('s3', region_name=os.getenv('AWS_REGION', 'us-east-1'))


class IndexTracker:
    """
    Tracks which documents have been processed and indexed
    Stores tracking information in S3 for persistence
    """

    def __init__(self):
        self.tracker_data = {
            'version': '1.0',
            'last_updated': None,
            'total_processed': 0,
            'processed_files': {},  # {s3_key: {'timestamp': ..., 'chunks': ..., 'status': ...}}
            'index_names': {
                'metadata': os.getenv('METADATA_INDEX_NAME'),
                'dense': os.getenv('DENSE_INDEX_NAME'),
                'sparse': os.getenv('SPARSE_INDEX_NAME')
            }
        }

    def download_tracker(self) -> bool:
        """
        Download tracker file from S3
        Returns True if found, False if not exists (first run)
        """
        try:
            print(f"📥 Downloading tracker from s3://{S3_BUCKET}/{S3_TRACKER_KEY}")
            response = s3_client.get_object(Bucket=S3_BUCKET, Key=S3_TRACKER_KEY)
            self.tracker_data = json.loads(response['Body'].read().decode('utf-8'))

            print(f"✓ Tracker loaded:")
            print(f"  - Last updated: {self.tracker_data['last_updated']}")
            print(f"  - Total processed: {self.tracker_data['total_processed']:,} files")
            print(f"  - Index names:")
            print(f"    • Metadata: {self.tracker_data['index_names']['metadata']}")
            print(f"    • Dense: {self.tracker_data['index_names']['dense']}")
            print(f"    • Sparse: {self.tracker_data['index_names']['sparse']}")

            return True

        except s3_client.exceptions.NoSuchKey:
            print(f"ℹ️  No existing tracker found (first run)")
            return False
        except Exception as e:
            print(f"⚠️  Error downloading tracker: {e}")
            return False

    def upload_tracker(self):
        """Upload tracker file to S3"""
        try:
            # Make a deep copy to avoid "dictionary changed size during iteration" error
            import copy
            tracker_copy = copy.deepcopy(self.tracker_data)
            
            # Update timestamp and counts on the copy
            tracker_copy['last_updated'] = datetime.utcnow().isoformat()
            tracker_copy['total_processed'] = len(tracker_copy['processed_files'])

            # Upload to S3 using the copy
            s3_client.put_object(
                Bucket=S3_BUCKET,
                Key=S3_TRACKER_KEY,
                Body=json.dumps(tracker_copy, indent=2),
                ContentType='application/json'
            )

            print(f"✓ Tracker uploaded to s3://{S3_BUCKET}/{S3_TRACKER_KEY}")
            print(f"  - Total processed: {tracker_copy['total_processed']:,} files")

        except Exception as e:
            print(f"❌ Error uploading tracker: {e}")
            # Don't raise - allow processing to continue even if upload fails
            # The tracker will be uploaded again on next checkpoint

    def is_processed(self, s3_key: str) -> bool:
        """Check if a document has been processed"""
        return s3_key in self.tracker_data['processed_files']

    def mark_processed(self, s3_key: str, num_chunks: int, status: str = 'success'):
        """Mark a document as processed"""
        self.tracker_data['processed_files'][s3_key] = {
            'timestamp': datetime.utcnow().isoformat(),
            'chunks': num_chunks,
            'status': status
        }

    def mark_failed(self, s3_key: str, error: str):
        """Mark a document as failed"""
        self.tracker_data['processed_files'][s3_key] = {
            'timestamp': datetime.utcnow().isoformat(),
            'chunks': 0,
            'status': 'failed',
            'error': str(error)
        }

    def get_processed_files(self) -> Set[str]:
        """Get set of all processed file keys"""
        return set(self.tracker_data['processed_files'].keys())

    def get_successful_files(self) -> Set[str]:
        """Get set of successfully processed file keys"""
        return {
            key for key, data in self.tracker_data['processed_files'].items()
            if data.get('status') == 'success'
        }

    def get_failed_files(self) -> List[Dict]:
        """Get list of failed files with error details"""
        failed = []
        for key, data in self.tracker_data['processed_files'].items():
            if data.get('status') == 'failed':
                failed.append({
                    'key': key,
                    'timestamp': data.get('timestamp'),
                    'error': data.get('error', 'Unknown error')
                })
        return failed

    def get_stats(self) -> Dict:
        """Get tracking statistics"""
        total = len(self.tracker_data['processed_files'])
        successful = len(self.get_successful_files())
        failed = len(self.get_failed_files())

        return {
            'total_processed': total,
            'successful': successful,
            'failed': failed,
            'success_rate': (successful / total * 100) if total > 0 else 0,
            'last_updated': self.tracker_data.get('last_updated'),
            'index_names': self.tracker_data.get('index_names', {})
        }

    def print_stats(self):
        """Print tracking statistics"""
        stats = self.get_stats()

        print("\n" + "="*60)
        print("INDEX TRACKER STATISTICS")
        print("="*60)
        print(f"Total Processed:  {stats['total_processed']:,} files")
        print(f"  ✓ Successful:   {stats['successful']:,} files ({stats['success_rate']:.1f}%)")
        print(f"  ✗ Failed:       {stats['failed']:,} files")
        print(f"\nLast Updated:     {stats['last_updated']}")
        print(f"\nIndex Names:")
        print(f"  • Metadata:     {stats['index_names'].get('metadata', 'N/A')}")
        print(f"  • Dense:        {stats['index_names'].get('dense', 'N/A')}")
        print(f"  • Sparse:       {stats['index_names'].get('sparse', 'N/A')}")
        print("="*60)

    def retry_failed_files(self) -> List[str]:
        """Get list of failed files to retry"""
        failed = self.get_failed_files()
        return [f['key'] for f in failed]

    def reset_failed_files(self):
        """Remove failed files from tracker (to retry them)"""
        failed_keys = [f['key'] for f in self.get_failed_files()]
        for key in failed_keys:
            del self.tracker_data['processed_files'][key]
        print(f"✓ Reset {len(failed_keys)} failed files for retry")


def main():
    """Test the tracker"""
    print("="*60)
    print("INDEX TRACKER TEST")
    print("="*60)

    tracker = IndexTracker()

    # Try to download existing tracker
    exists = tracker.download_tracker()

    if exists:
        # Show stats
        tracker.print_stats()

        # Show some sample processed files
        processed = list(tracker.get_processed_files())[:5]
        if processed:
            print(f"\nSample processed files:")
            for key in processed:
                data = tracker.tracker_data['processed_files'][key]
                print(f"  • {key}")
                print(f"    - Chunks: {data.get('chunks', 0)}")
                print(f"    - Status: {data.get('status', 'unknown')}")
                print(f"    - Time: {data.get('timestamp', 'N/A')}")

        # Show failed files if any
        failed = tracker.get_failed_files()
        if failed:
            print(f"\n⚠️  Failed files ({len(failed)}):")
            for f in failed[:5]:  # Show first 5
                print(f"  • {f['key']}")
                print(f"    Error: {f['error']}")
    else:
        print("\nThis appears to be the first run. No tracking data exists yet.")
        print("\nTracker will be created when you run the incremental indexer.")

    print("\n" + "="*60)


if __name__ == "__main__":
    main()
