#!/usr/bin/env python3
"""
Progress Monitor - Real-time dashboard for large-scale processing
Monitors checkpoints and displays progress, costs, and ETA
"""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import time

CHECKPOINT_DIR = 'checkpoints'
EXTRACTION_CHECKPOINT = f'{CHECKPOINT_DIR}/metadata_extraction_checkpoint.json'
MAPPING_CHECKPOINT = f'{CHECKPOINT_DIR}/taxonomy_mapping_checkpoint.json'
FAILED_DOCS_FILE = f'{CHECKPOINT_DIR}/failed_documents.json'
PROGRESS_LOG_FILE = f'{CHECKPOINT_DIR}/progress_log.txt'


def load_checkpoint(filepath):
    """Load checkpoint file"""
    if os.path.exists(filepath):
        try:
            with open(filepath, 'r') as f:
                return json.load(f)
        except:
            pass
    return None


def format_duration(seconds):
    """Format duration in human-readable format"""
    if seconds < 60:
        return f"{seconds:.0f}s"
    elif seconds < 3600:
        return f"{seconds/60:.1f}m"
    else:
        return f"{seconds/3600:.2f}h"


def display_extraction_progress():
    """Display metadata extraction progress"""
    checkpoint = load_checkpoint(EXTRACTION_CHECKPOINT)
    
    if not checkpoint:
        print("❌ No extraction checkpoint found")
        print("   Run: python simple_metadata_extractor_scale.py")
        return False
    
    stats = checkpoint['stats']
    start_time = datetime.fromisoformat(checkpoint['start_time'])
    last_update = datetime.fromisoformat(checkpoint['last_update'])
    elapsed = (last_update - start_time).total_seconds()
    
    processed = stats['processed']
    skipped = stats['skipped']
    failed = stats['failed']
    total = processed + skipped + failed
    
    print("\n" + "="*80)
    print("📊 METADATA EXTRACTION PROGRESS")
    print("="*80)
    
    print(f"\n⏱️  TIMING:")
    print(f"   Started:      {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"   Last Update:  {last_update.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"   Elapsed:      {format_duration(elapsed)}")
    
    print(f"\n📈 PROGRESS:")
    print(f"   Processed:    {processed:,}")
    print(f"   Skipped:      {skipped:,}")
    print(f"   Failed:       {failed:,}")
    print(f"   Total:        {total:,}")
    
    if processed > 0:
        rate = processed / elapsed if elapsed > 0 else 0
        print(f"   Rate:         {rate*3600:.0f} docs/hour")
    
    print(f"\n💰 COSTS:")
    print(f"   Input Tokens:  {stats['total_input_tokens']:,}")
    print(f"   Output Tokens: {stats['total_output_tokens']:,}")
    print(f"   Total Cost:    ${stats['total_cost']:.2f}")
    
    # Check if there are failed documents
    if os.path.exists(FAILED_DOCS_FILE):
        try:
            with open(FAILED_DOCS_FILE, 'r') as f:
                failed_docs = json.load(f)
            if failed_docs:
                print(f"\n⚠️  FAILURES:")
                print(f"   Failed docs:   {len(failed_docs)}")
                print(f"   Report:        {FAILED_DOCS_FILE}")
                
                # Show top 5 error types
                error_types = {}
                for doc in failed_docs:
                    error = doc.get('error', 'Unknown')
                    error_types[error] = error_types.get(error, 0) + 1
                
                print(f"\n   Top errors:")
                for error, count in sorted(error_types.items(), key=lambda x: x[1], reverse=True)[:5]:
                    print(f"     • {error}: {count}")
        except:
            pass
    
    print("\n" + "="*80)
    return True


def display_mapping_progress():
    """Display taxonomy mapping progress"""
    checkpoint = load_checkpoint(MAPPING_CHECKPOINT)
    
    if not checkpoint:
        print("\n❌ No mapping checkpoint found")
        print("   Run: python simple_taxonomy_mapper_scale.py")
        return False
    
    stats = checkpoint['stats']
    start_time = datetime.fromisoformat(checkpoint['start_time'])
    
    print("\n" + "="*80)
    print("📊 TAXONOMY MAPPING PROGRESS")
    print("="*80)
    
    print(f"\n⏱️  TIMING:")
    print(f"   Started:      {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    
    print(f"\n📈 PROGRESS:")
    print(f"   Mapped:       {stats['mapped']:,}")
    print(f"   Failed:       {stats['failed']:,}")
    
    print("\n" + "="*80)
    return True


def display_progress_log():
    """Display recent progress log entries"""
    if not os.path.exists(PROGRESS_LOG_FILE):
        return
    
    print("\n" + "="*80)
    print("📜 RECENT PROGRESS LOG (Last 5 entries)")
    print("="*80)
    
    try:
        with open(PROGRESS_LOG_FILE, 'r') as f:
            content = f.read()
        
        # Split by entry separator
        entries = content.split('━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━')
        
        # Get last 5 non-empty entries
        recent_entries = [e.strip() for e in entries if e.strip()][-5:]
        
        for entry in recent_entries:
            print(entry)
            print("─" * 80)
    
    except Exception as e:
        print(f"Could not read progress log: {e}")


def watch_progress(interval=30):
    """Watch progress in real-time"""
    print("\n🔄 WATCHING PROGRESS (Updates every {}s, Ctrl+C to stop)".format(interval))
    print("=" * 80)
    
    try:
        while True:
            # Clear screen (works on Unix/Linux)
            os.system('clear' if os.name != 'nt' else 'cls')
            
            print("\n" + "="*80)
            print(f"🔍 LIVE PROGRESS MONITOR - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print("="*80)
            
            # Display extraction progress
            extraction_ok = display_extraction_progress()
            
            # Display mapping progress
            mapping_ok = display_mapping_progress()
            
            if not extraction_ok and not mapping_ok:
                print("\n⏸️  No active processing detected")
                print("   Waiting for processing to start...")
            
            print(f"\n🔄 Next update in {interval}s... (Ctrl+C to stop)")
            
            time.sleep(interval)
    
    except KeyboardInterrupt:
        print("\n\n✓ Monitoring stopped")


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Progress Monitor for Large-Scale Processing')
    parser.add_argument('--watch', action='store_true', help='Watch progress in real-time')
    parser.add_argument('--interval', type=int, default=30, help='Update interval in seconds (default: 30)')
    parser.add_argument('--log', action='store_true', help='Show recent progress log entries')
    
    args = parser.parse_args()
    
    if not os.path.exists(CHECKPOINT_DIR):
        print(f"❌ Checkpoint directory not found: {CHECKPOINT_DIR}")
        print("\nNo processing detected. Start processing with:")
        print("  python simple_metadata_extractor_scale.py")
        return
    
    if args.watch:
        watch_progress(args.interval)
    else:
        # One-time display
        print("\n" + "="*80)
        print(f"🔍 PROGRESS MONITOR - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("="*80)
        
        extraction_ok = display_extraction_progress()
        mapping_ok = display_mapping_progress()
        
        if args.log:
            display_progress_log()
        
        if not extraction_ok and not mapping_ok:
            print("\n⏸️  No processing detected")
            print("\nStart processing with:")
            print("  python simple_metadata_extractor_scale.py")
        else:
            print("\n💡 TIP: Use --watch to monitor progress in real-time")
            print("   python progress_monitor.py --watch")


if __name__ == "__main__":
    main()



