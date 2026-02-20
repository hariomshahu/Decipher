#!/usr/bin/env python3
"""
Decfinder API - Document Discovery and Search
Helps users find USAID documents using AI-based and manual filters
"""

import os
import json
import boto3
from flask import jsonify, request
from typing import Dict, List, Optional
from dotenv import load_dotenv
from hybrid_retriever import HybridRetriever
from filter_extractor import FilterExtractor
from pinecone import Pinecone

load_dotenv()

# Configuration
PINECONE_API_KEY = os.getenv('PINECONE_API_KEY')
S3_BUCKET = os.getenv('S3_BUCKET')
AWS_REGION = os.getenv('AWS_REGION', 'eu-north-1')
METADATA_INDEX_NAME = os.getenv('METADATA_INDEX_NAME', 'usaid-metadata-prod')

# Initialize clients
pc = Pinecone(api_key=PINECONE_API_KEY)
s3_client = boto3.client('s3', region_name=AWS_REGION)
metadata_index = pc.Index(METADATA_INDEX_NAME)

# Initialize systems
hybrid_retriever = HybridRetriever()
filter_extractor = FilterExtractor()


def generate_presigned_url(s3_key, expiration=3600):
    """Generate presigned URL for S3 object"""
    try:
        url = s3_client.generate_presigned_url(
            'get_object',
            Params={'Bucket': S3_BUCKET, 'Key': s3_key},
            ExpiresIn=expiration
        )
        return url
    except Exception as e:
        print(f"Error generating presigned URL: {e}")
        return None


def filter_unknown_values(data_list):
    """Filter out 'unknown' values from a list"""
    if not isinstance(data_list, list):
        return data_list
    return [item for item in data_list if item and item != 'unknown' and str(item).lower() != 'unknown']


def clean_document_metadata(metadata):
    """Clean document metadata by removing 'unknown' values"""
    # Create a copy to avoid modifying the original
    cleaned = metadata.copy() if isinstance(metadata, dict) else {}
    
    # Filter sectors
    sectors = cleaned.get('sectors', [])
    if isinstance(sectors, list):
        cleaned['sectors'] = filter_unknown_values(sectors)
    elif sectors:
        # Handle single sector value
        cleaned['sectors'] = [sectors] if sectors != 'unknown' and str(sectors).lower() != 'unknown' else []
    
    # Filter countries
    countries = cleaned.get('country', [])
    if isinstance(countries, list):
        cleaned['countries'] = filter_unknown_values(countries)
    elif countries:
        # Handle single country value
        cleaned['countries'] = [countries] if countries != 'unknown' and str(countries).lower() != 'unknown' else []
    else:
        cleaned['countries'] = []
    
    # Filter fiscal_year
    fiscal_year = cleaned.get('fiscal_year', [])
    if isinstance(fiscal_year, list):
        cleaned['fiscal_year'] = filter_unknown_values(fiscal_year)
    elif fiscal_year:
        # Handle single fiscal year value
        cleaned['fiscal_year'] = [fiscal_year] if fiscal_year != 'unknown' and str(fiscal_year).lower() != 'unknown' else []
    else:
        cleaned['fiscal_year'] = []
    
    # Filter region
    region = cleaned.get('region')
    if region == 'unknown' or (isinstance(region, str) and region.lower() == 'unknown'):
        cleaned['region'] = None
    
    return cleaned


def register_decfinder_routes(app):
    """Register Decfinder API routes"""
    
    @app.route('/api/decfinder/list', methods=['GET'])
    def list_documents():
        """
        List documents with pagination.
        - If no filters: Use S3 metadata files directly
        - If filters provided: Use Pinecone metadata index
        """
        try:
            page = int(request.args.get('page', 1))
            per_page = int(request.args.get('per_page', 20))
            
            # Build filter if provided - support multiple values
            filters = {}
            region = request.args.getlist('region')  # Get all region values
            country = request.args.getlist('country')  # Get all country values
            sector = request.args.getlist('sector')  # Get all sector values
            fiscal_year = request.args.getlist('fiscal_year')  # Get all fiscal_year values
            
            if region:
                filters['region'] = region  # Keep as list for consistency
            if country:
                filters['country'] = country
            if sector:
                filters['sectors'] = sector
            if fiscal_year:
                filters['fiscal_year'] = fiscal_year
            
            # If filters are provided, use Pinecone index
            if filters:
                return _list_from_pinecone(page, per_page, filters)
            else:
                # No filters - use S3 metadata files directly
                return _list_from_s3(page, per_page)
                
        except Exception as e:
            print(f"Error in list_documents: {e}")
            import traceback
            traceback.print_exc()
            return jsonify({'success': False, 'error': str(e)}), 500
    
    # Estimated total - no need to count all files
    ESTIMATED_TOTAL = 90000  # Approximate document count
    
    def _list_from_s3(page: int, per_page: int):
        """List documents from S3 metadata files with pagination - OPTIMIZED"""
        import concurrent.futures
        
        try:
            S3_METADATA_PREFIX = os.getenv('S3_METADATA_PREFIX', 'metadata/')
            
            # Calculate how many files to skip
            skip_count = (page - 1) * per_page
            fetch_count = per_page + 10  # Fetch a few extra in case of invalid files
            
            # Use S3 pagination to skip to the right position
            # Fetch only the files we need for this page
            metadata_file_keys = []
            files_skipped = 0
            continuation_token = None
            
            while len(metadata_file_keys) < fetch_count:
                # Request a batch of files
                list_kwargs = {
                    'Bucket': S3_BUCKET,
                    'Prefix': S3_METADATA_PREFIX,
                    'MaxKeys': min(1000, skip_count - files_skipped + fetch_count) if files_skipped < skip_count else fetch_count
                }
                if continuation_token:
                    list_kwargs['ContinuationToken'] = continuation_token
                
                response = s3_client.list_objects_v2(**list_kwargs)
                
                if 'Contents' not in response:
                    break
                
                for obj in response['Contents']:
                    if not obj['Key'].endswith('.metadata.json'):
                        continue
                    
                    # Skip files until we reach the right page
                    if files_skipped < skip_count:
                        files_skipped += 1
                        continue
                    
                    metadata_file_keys.append(obj['Key'])
                    if len(metadata_file_keys) >= fetch_count:
                        break
                
                # Check if there are more files
                if not response.get('IsTruncated', False):
                    break
                continuation_token = response.get('NextContinuationToken')
            
            if not metadata_file_keys:
                return jsonify({
                    'success': True,
                    'documents': [],
                    'pagination': {
                        'page': page,
                        'per_page': per_page,
                        'total': ESTIMATED_TOTAL,
                        'total_pages': ESTIMATED_TOTAL // per_page
                    }
                })
            
            # Fetch metadata files in parallel for speed
            def fetch_metadata(file_key):
                try:
                    response = s3_client.get_object(Bucket=S3_BUCKET, Key=file_key)
                    return json.loads(response['Body'].read().decode('utf-8'))
                except Exception as e:
                    print(f"Error fetching {file_key}: {e}")
                    return None
            
            # Use ThreadPoolExecutor for parallel fetching
            documents = []
            seen_s3_keys = set()
            
            with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
                # Submit all fetch tasks
                future_to_key = {executor.submit(fetch_metadata, key): key for key in metadata_file_keys}
                
                # Process results as they complete
                for future in concurrent.futures.as_completed(future_to_key):
                    if len(documents) >= per_page:
                        break
                    
                    metadata = future.result()
                    if not metadata:
                        continue
                    
                    s3_key = metadata.get('s3_key')
                    if not s3_key or s3_key in seen_s3_keys:
                        continue
                    
                    seen_s3_keys.add(s3_key)
                    
                    # Clean metadata to remove 'unknown' values
                    cleaned_metadata = clean_document_metadata(metadata.copy())
                    
                    # Add document
                    documents.append({
                        'id': s3_key,
                        'title': cleaned_metadata.get('title', 'Unknown'),
                        'region': cleaned_metadata.get('region'),
                        'countries': cleaned_metadata.get('countries', cleaned_metadata.get('country', [])),
                        'sectors': cleaned_metadata.get('sectors', []),
                        'fiscal_year': cleaned_metadata.get('fiscal_year', []),
                        'document_date': cleaned_metadata.get('document_date'),
                        'summary': cleaned_metadata.get('summary', '') if cleaned_metadata.get('summary') else '',
                        's3_key': s3_key,
                        'url': generate_presigned_url(s3_key),
                        'score': 1.0
                    })
            
            # Sort by title for consistent ordering
            documents.sort(key=lambda x: x.get('title', ''))
            
            # Limit to exactly per_page documents
            documents = documents[:per_page]
            
            # Check if there are more documents (for "has more" indicator)
            has_more = len(metadata_file_keys) > per_page
            
            return jsonify({
                'success': True,
                'documents': documents,
                'pagination': {
                    'page': page,
                    'per_page': per_page,
                    'total': ESTIMATED_TOTAL,
                    'total_pages': ESTIMATED_TOTAL // per_page,
                    'has_more': has_more
                }
            })
            
        except Exception as e:
            print(f"Error in _list_from_s3: {e}")
            import traceback
            traceback.print_exc()
            return jsonify({'success': False, 'error': str(e)}), 500
    
    def _list_from_pinecone(page: int, per_page: int, filters: Dict):
        """List documents from Pinecone metadata index with filters"""
        try:
            # Use Pinecone metadata index for fast querying with filters
            query_embedding = hybrid_retriever.get_embedding("document report")
            if not query_embedding:
                return jsonify({'success': False, 'error': 'Failed to generate query embedding'}), 500
            
            # Build Pinecone filter
            pinecone_filter = hybrid_retriever.build_filter(filters) if filters else {}
            
            # Limit to top 200 results when filters are applied
            top_k = 200
            
            results = metadata_index.query(
                vector=query_embedding,
                top_k=top_k,
                include_metadata=True,
                filter=pinecone_filter if pinecone_filter else None
            )
            
            matches = results.get('matches', [])
            
            # Process results
            documents = []
            seen_s3_keys = set()
            
            for match in matches:
                # Handle both dict format and Pinecone match format
                if isinstance(match, dict):
                    metadata = match.get('metadata', {})
                    s3_key = metadata.get('s3_key')
                    match_id = match.get('id')
                else:
                    # Direct Pinecone match
                    metadata = match.metadata if hasattr(match, 'metadata') else {}
                    s3_key = metadata.get('s3_key')
                    match_id = match.id if hasattr(match, 'id') else None
                
                if s3_key and s3_key not in seen_s3_keys:
                    seen_s3_keys.add(s3_key)
                    
                    # Clean metadata to remove 'unknown' values
                    cleaned_metadata = clean_document_metadata(metadata.copy())
                    
                    documents.append({
                        'id': match_id or s3_key,
                        'title': cleaned_metadata.get('title', 'Unknown'),
                        'region': cleaned_metadata.get('region'),
                        'countries': cleaned_metadata.get('countries', cleaned_metadata.get('country', [])),
                        'sectors': cleaned_metadata.get('sectors', []),
                        'fiscal_year': cleaned_metadata.get('fiscal_year', []),
                        'document_date': cleaned_metadata.get('document_date'),
                        'summary': cleaned_metadata.get('summary', '') if cleaned_metadata.get('summary') else '',
                        's3_key': s3_key,
                        'url': generate_presigned_url(s3_key),
                        'score': 1.0  # All documents have same relevance in list mode
                    })
            
            # Sort by title for consistent ordering
            documents.sort(key=lambda x: x.get('title', ''))
            
            # Calculate total - limited to top 200 when filters are applied
            total = len(documents)
            # Total is limited to top_k (200) when filters are applied
            
            # Paginate
            start = (page - 1) * per_page
            end = start + per_page
            paginated_docs = documents[start:end]
            
            return jsonify({
                'success': True,
                'documents': paginated_docs,
                'pagination': {
                    'page': page,
                    'per_page': per_page,
                    'total': total,
                    'total_pages': (total + per_page - 1) // per_page if total > 0 else 0
                }
            })
            
        except Exception as e:
            print(f"Error in _list_from_pinecone: {e}")
            import traceback
            traceback.print_exc()
            return jsonify({'success': False, 'error': str(e)}), 500
    
    @app.route('/api/decfinder/search', methods=['POST'])
    def search_documents():
        """Search documents using AI-based or manual filters"""
        try:
            data = request.get_json()
            query = data.get('query', '')
            manual_filters = data.get('filters', {})
            page = int(data.get('page', 1))
            per_page = int(data.get('per_page', 20))
            
            # Normalize manual filters to handle arrays
            filters = {}
            if manual_filters.get('region'):
                filters['region'] = manual_filters['region'] if isinstance(manual_filters['region'], list) else [manual_filters['region']]
            if manual_filters.get('country'):
                filters['country'] = manual_filters['country'] if isinstance(manual_filters['country'], list) else [manual_filters['country']]
            if manual_filters.get('sectors'):
                filters['sectors'] = manual_filters['sectors'] if isinstance(manual_filters['sectors'], list) else [manual_filters['sectors']]
            if manual_filters.get('fiscal_year'):
                filters['fiscal_year'] = manual_filters['fiscal_year'] if isinstance(manual_filters['fiscal_year'], list) else [manual_filters['fiscal_year']]
            
            if query:
                # Extract filters from query using AI
                ai_filters = filter_extractor.extract_filters_from_query(query)
                if ai_filters:
                    # Merge AI filters with manual filters (manual takes precedence)
                    for key, value in ai_filters.items():
                        if key not in filters or not filters[key]:
                            filters[key] = value
                        elif isinstance(filters[key], list) and isinstance(value, list):
                            # Merge lists
                            filters[key] = list(set(filters[key] + value))
            
            # Use hybrid retriever to search
            # We'll use metadata index search for document discovery
            if query and query.strip():
                # Use actual query - limit to top 200 results
                results = hybrid_retriever.search_metadata_index(
                    query=query,
                    filters=filters,
                    top_k=200  # Limit to top 200 results
                )
                # search_metadata_index returns a list of dicts
                matches = results if isinstance(results, list) else []
            else:
                # No query - just filter - limit to top 200 results
                query_embedding = hybrid_retriever.get_embedding("document report")
                if not query_embedding:
                    return jsonify({'success': False, 'error': 'Failed to generate query embedding'}), 500
                
                pinecone_filter = hybrid_retriever.build_filter(filters) if filters else {}
                results = metadata_index.query(
                    vector=query_embedding,
                    top_k=200,  # Limit to top 200 results
                    include_metadata=True,
                    filter=pinecone_filter if pinecone_filter else None
                )
                matches = results.get('matches', [])
            
            # Process results
            documents = []
            seen_s3_keys = set()
            
            for match in matches:
                # Handle both dict format from search_metadata_index and Pinecone match format
                if isinstance(match, dict):
                    metadata = match.get('metadata', {})
                    s3_key = metadata.get('s3_key')
                    match_id = match.get('id')
                    score = match.get('score', 0)
                else:
                    # Direct Pinecone match
                    metadata = match.metadata if hasattr(match, 'metadata') else {}
                    s3_key = metadata.get('s3_key')
                    match_id = match.id if hasattr(match, 'id') else None
                    score = match.score if hasattr(match, 'score') else 0
                
                if s3_key and s3_key not in seen_s3_keys:
                    seen_s3_keys.add(s3_key)
                    
                    # Clean metadata to remove 'unknown' values
                    cleaned_metadata = clean_document_metadata(metadata.copy())
                    
                    documents.append({
                        'id': match_id,
                        'title': cleaned_metadata.get('title', 'Unknown'),
                        'region': cleaned_metadata.get('region'),
                        'countries': cleaned_metadata.get('countries', cleaned_metadata.get('country', [])),
                        'sectors': cleaned_metadata.get('sectors', []),
                        'fiscal_year': cleaned_metadata.get('fiscal_year', []),
                        'document_date': cleaned_metadata.get('document_date'),
                        'summary': cleaned_metadata.get('summary', '') if cleaned_metadata.get('summary') else '',
                        's3_key': s3_key,
                        'url': generate_presigned_url(s3_key),
                        'score': score
                    })
            
            # Sort by relevance score
            documents.sort(key=lambda x: x.get('score', 0), reverse=True)
            
            # Paginate
            total = len(documents)
            start = (page - 1) * per_page
            end = start + per_page
            paginated_docs = documents[start:end]
            
            return jsonify({
                'success': True,
                'documents': paginated_docs,
                'extracted_filters': filters if query else {},
                'pagination': {
                    'page': page,
                    'per_page': per_page,
                    'total': total,
                    'total_pages': (total + per_page - 1) // per_page
                }
            })
            
        except Exception as e:
            return jsonify({'success': False, 'error': str(e)}), 500
    
    @app.route('/api/decfinder/filters', methods=['GET'])
    def get_filter_options():
        """Get available filter options from taxonomy mappings"""
        try:
            # Get unique values from taxonomy mappings
            taxonomy_file = 'checkpoints/taxonomy_mappings_perfect.json'
            
            if os.path.exists(taxonomy_file):
                with open(taxonomy_file, 'r') as f:
                    taxonomy = json.load(f)
                
                # Extract unique values for each field
                regions = set()
                countries = set()
                sectors = set()
                fiscal_years = set()
                
                # Extract regions - get unique values from the region dict
                region_data = taxonomy.get('region', {})
                if isinstance(region_data, dict):
                    # Get unique standardized region names (values)
                    for value in region_data.values():
                        if value and value != 'unknown' and str(value).lower() != 'unknown':
                            regions.add(value)
                
                # Extract countries - get keys from the country dict
                country_data = taxonomy.get('country', {})
                if isinstance(country_data, dict):
                    for key in country_data.keys():
                        if key and key != 'unknown' and str(key).lower() != 'unknown':
                            countries.add(key)
                
                # Extract sectors - could be dict or list
                sectors_data = taxonomy.get('sectors', {})
                if isinstance(sectors_data, dict):
                    # If dict, get keys
                    for key in sectors_data.keys():
                        if key and key != 'unknown' and str(key).lower() != 'unknown':
                            sectors.add(key)
                elif isinstance(sectors_data, list):
                    # If list, get all values
                    for sector in sectors_data:
                        if sector and sector != 'unknown' and str(sector).lower() != 'unknown':
                            sectors.add(sector)
                
                # Extract fiscal years - could be dict or list
                fy_data = taxonomy.get('fiscal_year', {})
                if isinstance(fy_data, dict):
                    # If dict, get keys
                    for key in fy_data.keys():
                        if key and key != 'unknown' and str(key).lower() != 'unknown':
                            fiscal_years.add(key)
                elif isinstance(fy_data, list):
                    # If list, get all values
                    for fy in fy_data:
                        if fy and fy != 'unknown' and str(fy).lower() != 'unknown':
                            fiscal_years.add(fy)
                
                return jsonify({
                    'success': True,
                    'filters': {
                        'regions': sorted(list(regions)),
                        'countries': sorted(list(countries)),
                        'sectors': sorted(list(sectors)),
                        'fiscal_years': sorted(list(fiscal_years))
                    }
                })
            else:
                return jsonify({
                    'success': True,
                    'filters': {
                        'regions': [],
                        'countries': [],
                        'sectors': [],
                        'fiscal_years': []
                    }
                })
                
        except Exception as e:
            print(f"Error in get_filter_options: {e}")
            import traceback
            traceback.print_exc()
            return jsonify({'success': False, 'error': str(e)}), 500

