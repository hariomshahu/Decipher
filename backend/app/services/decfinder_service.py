"""
Decfinder service module — Flask-free home for the Decfinder feature's
helper functions and shared singletons (Pinecone metadata index,
`HybridRetriever`, `FilterExtractor`, S3 client).

The FastAPI router at `app.routers.decfinder` consumes this module
directly. There is no Flask dependency anywhere in the Decfinder stack
anymore.

Singletons are constructed eagerly at import time so the first request
doesn't pay the (large) initialization cost.
"""

from __future__ import annotations

import os
from typing import Any

import boto3
from botocore.config import Config
from dotenv import load_dotenv
from pinecone import Pinecone

# `HybridRetriever` and `FilterExtractor` live as top-level modules in the
# legacy backend layout. They're on the container's PYTHONPATH (set to
# `/app/backend` by supervisord) so a plain import works.
from hybrid_retriever import HybridRetriever
from filter_extractor import FilterExtractor

load_dotenv()

PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
S3_BUCKET = os.getenv("S3_BUCKET")
AWS_REGION = os.getenv("AWS_REGION", "eu-north-1")
# The S3 bucket (`usaid-processed-files`) lives in eu-north-1, but the
# generic `AWS_REGION` env is set to us-east-1 in some environments
# (Bedrock lives there). Use a dedicated `ANALYSIS_S3_REGION` for the
# S3 client so SigV4 signs with the bucket's actual region — matches
# the pattern in app/dependencies/clients.py.
S3_REGION = os.getenv("ANALYSIS_S3_REGION", "eu-north-1")
METADATA_INDEX_NAME = os.getenv("METADATA_INDEX_NAME", "usaid-metadata-prod")
S3_METADATA_PREFIX = os.getenv("S3_METADATA_PREFIX", "metadata/")

# Eagerly create shared clients so the first /api/decfinder/* request
# isn't slowed down by Pinecone / boto3 cold-start.
_pc = Pinecone(api_key=PINECONE_API_KEY) if PINECONE_API_KEY else None
metadata_index = _pc.Index(METADATA_INDEX_NAME) if _pc else None

# eu-north-1 (and every region launched after Jan 2014) only accepts
# SigV4 for S3, so we MUST force `signature_version="s3v4"` here —
# otherwise older botocore versions emit SigV2 presigned URLs that
# AWS rejects with `InvalidRequest: ... use AWS4-HMAC-SHA256`.
s3_client = boto3.client(
    "s3",
    region_name=S3_REGION,
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "virtual"},
    ),
)

hybrid_retriever = HybridRetriever()
filter_extractor = FilterExtractor()


def generate_presigned_url(s3_key: str, expiration: int = 3600) -> str | None:
    """Generate a presigned GET URL for an S3 object. Returns None on error."""
    if not s3_key or not S3_BUCKET:
        return None
    try:
        return s3_client.generate_presigned_url(
            "get_object",
            Params={"Bucket": S3_BUCKET, "Key": s3_key},
            ExpiresIn=expiration,
        )
    except Exception as e:
        print(f"Error generating presigned URL for {s3_key}: {e}")
        return None


def filter_unknown_values(data_list: Any) -> Any:
    """Strip 'unknown' (any case) values from a list of taxonomy strings."""
    if not isinstance(data_list, list):
        return data_list
    return [
        item
        for item in data_list
        if item and item != "unknown" and str(item).lower() != "unknown"
    ]


def clean_document_metadata(metadata: dict | None) -> dict:
    """Return a copy of `metadata` with 'unknown' taxonomy values stripped.

    Keeps the API surface stable for the frontend: `sectors`, `countries`,
    `fiscal_year` always come back as cleaned lists, `region` is set to None
    instead of the string "unknown".
    """
    cleaned = dict(metadata) if isinstance(metadata, dict) else {}

    sectors = cleaned.get("sectors", [])
    if isinstance(sectors, list):
        cleaned["sectors"] = filter_unknown_values(sectors)
    elif sectors:
        cleaned["sectors"] = (
            [sectors]
            if sectors != "unknown" and str(sectors).lower() != "unknown"
            else []
        )

    countries = cleaned.get("country", [])
    if isinstance(countries, list):
        cleaned["countries"] = filter_unknown_values(countries)
    elif countries:
        cleaned["countries"] = (
            [countries]
            if countries != "unknown" and str(countries).lower() != "unknown"
            else []
        )
    else:
        cleaned["countries"] = []

    fiscal_year = cleaned.get("fiscal_year", [])
    if isinstance(fiscal_year, list):
        cleaned["fiscal_year"] = filter_unknown_values(fiscal_year)
    elif fiscal_year:
        cleaned["fiscal_year"] = (
            [fiscal_year]
            if fiscal_year != "unknown" and str(fiscal_year).lower() != "unknown"
            else []
        )
    else:
        cleaned["fiscal_year"] = []

    region = cleaned.get("region")
    if region == "unknown" or (isinstance(region, str) and region.lower() == "unknown"):
        cleaned["region"] = None

    return cleaned


__all__ = [
    "S3_BUCKET",
    "AWS_REGION",
    "S3_METADATA_PREFIX",
    "METADATA_INDEX_NAME",
    "metadata_index",
    "s3_client",
    "hybrid_retriever",
    "filter_extractor",
    "generate_presigned_url",
    "clean_document_metadata",
    "filter_unknown_values",
]
