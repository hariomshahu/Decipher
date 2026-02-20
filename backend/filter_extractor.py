#!/usr/bin/env python3
"""
Filter Extraction and Taxonomy Mapping for Queries

Extracts metadata filters from natural language queries and maps them
to standardized taxonomy values using AWS Nova Pro.
"""

import os
import json
import boto3
from typing import Dict, List, Optional
from dotenv import load_dotenv

load_dotenv()

# Taxonomy definitions
STANDARD_REGIONS = [
    'Sub-Saharan Africa',
    'Middle East & North Africa',
    'Asia & Pacific',
    'Latin America & Caribbean',
    'Europe & Eurasia',
    'Global',
    'Multi-Regional',
    'unknown'
]

STANDARD_COUNTRIES = [
    # Sub-Saharan Africa
    'Kenya', 'Ethiopia', 'Tanzania', 'Uganda', 'Rwanda', 'Burundi',
    'Nigeria', 'Ghana', 'Senegal', 'Mali', 'Niger', 'Burkina Faso',
    'South Africa', 'Mozambique', 'Zambia', 'Zimbabwe', 'Malawi', 'Botswana',
    'Congo (Kinshasa)', 'Congo (Brazzaville)', 'Angola', 'Cameroon',
    'Somalia', 'South Sudan', 'Sudan', 'Namibia', 'Lesotho', 'Eswatini',
    'Sao Tome and Principe', 'Mauritania',
    'Guinea', 'Guinea-Bissau', 'Liberia', 'Sierra Leone', 'Togo', 'Benin',
    'Ivory Coast', 'Chad', 'Central African Republic', 'Gabon', 'Equatorial Guinea',
    'Madagascar', 'Mauritius', 'Seychelles', 'Comoros', 'Djibouti', 'Eritrea',
    'Cape Verde', 'Gambia',

    # Middle East & North Africa
    'Egypt', 'Morocco', 'Jordan', 'Lebanon', 'Tunisia', 'Yemen',
    'Iraq', 'Palestine', 'Libya', 'Syria', 'Algeria', 'West Bank and Gaza',

    # Asia & Pacific
    'Afghanistan', 'Pakistan', 'Bangladesh', 'India', 'Nepal', 'Sri Lanka', 'Bhutan', 'Maldives',
    'Indonesia', 'Philippines', 'Vietnam', 'Cambodia', 'Myanmar', 'Thailand', 'Laos',
    'Malaysia', 'Singapore', 'Timor-Leste', 'Papua New Guinea', 'Brunei',
    'Mongolia', 'Fiji', 'Samoa', 'Tonga', 'Vanuatu', 'Solomon Islands',
    'Kiribati', 'Micronesia', 'Palau', 'Marshall Islands', 'Nauru', 'Tuvalu',
    'China', 'Japan', 'South Korea', 'North Korea', 'Taiwan',

    # Latin America & Caribbean
    'Mexico', 'Guatemala', 'Honduras', 'El Salvador', 'Nicaragua', 'Costa Rica',
    'Colombia', 'Peru', 'Bolivia', 'Ecuador', 'Brazil', 'Panama', 'Venezuela',
    'Haiti', 'Dominican Republic', 'Jamaica', 'Cuba', 'Belize', 'Guyana', 'Suriname',
    'Trinidad and Tobago', 'Barbados', 'Bahamas', 'Grenada', 'Saint Lucia',
    'Saint Vincent and the Grenadines', 'Antigua and Barbuda', 'Dominica',
    'Saint Kitts and Nevis', 'Argentina', 'Chile', 'Uruguay', 'Paraguay',

    # Europe & Eurasia
    'Ukraine', 'Georgia', 'Armenia', 'Moldova', 'Kosovo', 'Albania', 'Serbia',
    'Bosnia and Herzegovina', 'North Macedonia', 'Montenegro', 'Croatia',
    'Kazakhstan', 'Kyrgyzstan', 'Tajikistan', 'Turkmenistan', 'Uzbekistan',
    'Azerbaijan', 'Belarus', 'Russia',

    # Special
    'Multi-Country', 'Regional', 'Global', 'unknown'
]

STANDARD_SECTORS = [
    'Agriculture & Food Security',
    'Democracy & Governance',
    'Economic Growth & Trade',
    'Education',
    'Environment & Climate Change',
    'Gender Equality & Women\'s Empowerment',
    'Global Health',
    'Humanitarian Assistance',
    'Water & Sanitation',
    'Conflict Prevention & Stabilization',
    'Infrastructure & Energy',
    'Science & Technology',
    'unknown'
]

STANDARD_BENEFICIARIES = [
    'Women',
    'Youth',
    'Children',
    'Farmers',
    'Small & Medium Enterprises',
    'Civil Society Organizations',
    'Government Institutions',
    'Rural Communities',
    'Urban Communities',
    'Refugees & Displaced Persons',
    'Private Sector',
    'Healthcare Workers',
    'Teachers & Educators',
    'Persons with Disabilities',
    'Indigenous Peoples',
    'Elderly',
    'LGBTQ+ Communities',
    'Internally Displaced Persons',
    'Low-Income Communities',
    'Microenterprises',
    'Faith-Based Organizations',
    'Students',
    'Local Government',
    'unknown'
]


class FilterExtractor:
    """Extract and map filters from natural language queries"""

    def __init__(self):
        aws_region = os.getenv('AWS_REGION', 'us-east-1')
        self.bedrock_runtime = boto3.client(
            'bedrock-runtime',
            region_name=aws_region
        )
        # Use region-specific cross-region inference profile for Nova Pro
        # Format: <region>.amazon.nova-pro-v1:0
        region_prefix = aws_region.split('-')[0]  # us, eu, ap, etc.
        self.model_id = f'{region_prefix}.amazon.nova-pro-v1:0'

    def extract_filters_from_query(self, query: str) -> Dict:
        """
        Extract metadata filters from natural language query using AWS Nova Pro

        Args:
            query: Natural language search query

        Returns:
            Dict with extracted filters mapped to taxonomy
        """

        # Build extraction prompt
        prompt = f"""You are a metadata extraction system for USAID documents. Extract metadata filters from the user query and map them to standardized taxonomy values.

**User Query**: "{query}"

**Standardized Taxonomy**:

REGIONS (choose one or "unknown"):
{', '.join(STANDARD_REGIONS)}

COUNTRIES (choose multiple if mentioned, or "unknown"):
{', '.join(STANDARD_COUNTRIES[:50])}... (and more)

SECTORS (choose multiple if mentioned, or "unknown"):
{', '.join(STANDARD_SECTORS)}

TARGET BENEFICIARIES (choose multiple if mentioned, or "unknown"):
{', '.join(STANDARD_BENEFICIARIES)}

FISCAL YEARS (extract any mentioned, format as FY2024, FY2023, etc., or "unknown")

**Instructions**:
1. Analyze the query carefully
2. Extract only filters that are EXPLICITLY mentioned or clearly implied
3. Map extracted values to the standardized taxonomy above
4. Use "unknown" if not mentioned or unclear
5. For array fields (country, sectors, beneficiaries), return multiple values if applicable
6. Return JSON only, no explanation

**Output Format** (JSON only):
{{
  "region": "region name or unknown",
  "country": ["country1", "country2"] or ["unknown"],
  "sectors": ["sector1", "sector2"] or ["unknown"],
  "target_beneficiaries": ["beneficiary1"] or ["unknown"],
  "fiscal_year": ["FY2024"] or ["unknown"]
}}

Extract filters now:"""

        try:
            # Call AWS Nova Pro
            response = self.bedrock_runtime.converse(
                modelId=self.model_id,
                messages=[
                    {
                        "role": "user",
                        "content": [{"text": prompt}]
                    }
                ],
                inferenceConfig={
                    "maxTokens": 500,
                    "temperature": 0.1
                }
            )

            # Parse response
            output_text = response['output']['message']['content'][0]['text']

            # Extract JSON from response (handle markdown code blocks)
            output_text = output_text.strip()
            if output_text.startswith('```json'):
                output_text = output_text[7:]
            if output_text.startswith('```'):
                output_text = output_text[3:]
            if output_text.endswith('```'):
                output_text = output_text[:-3]
            output_text = output_text.strip()

            filters = json.loads(output_text)

            # Clean up filters - remove "unknown" values and empty arrays
            cleaned_filters = {}

            for key, value in filters.items():
                if isinstance(value, list):
                    # Remove "unknown" from arrays
                    cleaned_values = [v for v in value if v != "unknown"]
                    if cleaned_values:
                        cleaned_filters[key] = cleaned_values
                elif value and value != "unknown":
                    cleaned_filters[key] = value

            return cleaned_filters

        except Exception as e:
            print(f"Error extracting filters: {e}")
            return {}

    def validate_filters(self, filters: Dict) -> Dict:
        """
        Validate extracted filters against taxonomy

        Returns validated filters with validation metadata
        """
        validated = {
            'filters': {},
            'validation': {
                'valid': True,
                'warnings': []
            }
        }

        # Validate region
        if 'region' in filters:
            if filters['region'] in STANDARD_REGIONS:
                validated['filters']['region'] = filters['region']
            else:
                validated['validation']['warnings'].append(
                    f"Region '{filters['region']}' not in taxonomy"
                )

        # Validate countries
        if 'country' in filters:
            valid_countries = []
            for country in filters['country'] if isinstance(filters['country'], list) else [filters['country']]:
                if country in STANDARD_COUNTRIES:
                    valid_countries.append(country)
                else:
                    validated['validation']['warnings'].append(
                        f"Country '{country}' not in taxonomy"
                    )
            if valid_countries:
                validated['filters']['country'] = valid_countries

        # Validate sectors
        if 'sectors' in filters:
            valid_sectors = []
            for sector in filters['sectors'] if isinstance(filters['sectors'], list) else [filters['sectors']]:
                if sector in STANDARD_SECTORS:
                    valid_sectors.append(sector)
                else:
                    validated['validation']['warnings'].append(
                        f"Sector '{sector}' not in taxonomy"
                    )
            if valid_sectors:
                validated['filters']['sectors'] = valid_sectors

        # Validate beneficiaries
        if 'target_beneficiaries' in filters:
            valid_beneficiaries = []
            for ben in filters['target_beneficiaries'] if isinstance(filters['target_beneficiaries'], list) else [filters['target_beneficiaries']]:
                if ben in STANDARD_BENEFICIARIES:
                    valid_beneficiaries.append(ben)
                else:
                    validated['validation']['warnings'].append(
                        f"Beneficiary '{ben}' not in taxonomy"
                    )
            if valid_beneficiaries:
                validated['filters']['target_beneficiaries'] = valid_beneficiaries

        # Validate fiscal years (basic format check)
        if 'fiscal_year' in filters:
            valid_years = []
            for year in filters['fiscal_year'] if isinstance(filters['fiscal_year'], list) else [filters['fiscal_year']]:
                if year.startswith('FY') and len(year) == 6:
                    valid_years.append(year)
                else:
                    validated['validation']['warnings'].append(
                        f"Fiscal year '{year}' has invalid format (should be FY2024)"
                    )
            if valid_years:
                validated['filters']['fiscal_year'] = valid_years

        if validated['validation']['warnings']:
            validated['validation']['valid'] = False

        return validated


def main():
    """Test filter extraction"""
    extractor = FilterExtractor()

    test_queries = [
        "Show me agriculture projects in Kenya from 2023",
        "Development projects that helped women in Tanzania",
        "Education programs in Latin America for youth",
        "Health projects in Sub-Saharan Africa",
        "Water and sanitation projects for rural communities in Nicaragua",
    ]

    print("="*80)
    print("FILTER EXTRACTION TEST")
    print("="*80)

    for query in test_queries:
        print(f"\n📝 Query: {query}")
        print("-" * 80)

        # Extract filters
        filters = extractor.extract_filters_from_query(query)
        print(f"✓ Extracted filters:")
        print(json.dumps(filters, indent=2))

        # Validate
        validated = extractor.validate_filters(filters)
        print(f"\n✓ Validated filters:")
        print(json.dumps(validated, indent=2))
        print()


if __name__ == "__main__":
    main()
