"""
Shared singleton clients initialized during FastAPI lifespan.

Usage in endpoints / services:
    from app.dependencies.clients import get_bedrock, get_s3, get_retrieval_system, get_filter_extractor
"""

import os
import sys
from typing import Any

import boto3
from botocore.config import Config

from app.config import settings

_bedrock_runtime: Any = None
_s3_client: Any = None
_retrieval_system: Any = None
_filter_extractor: Any = None

_S3_REGION = os.environ.get("ANALYSIS_S3_REGION", "eu-north-1")


def init_clients() -> None:
    """Called once during lifespan startup."""
    global _bedrock_runtime, _s3_client, _retrieval_system, _filter_extractor

    _bedrock_runtime = boto3.client(
        "bedrock-runtime", region_name=settings.aws_region
    )
    _s3_client = boto3.client(
        "s3",
        region_name=_S3_REGION,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
        ),
    )

    try:
        sys.path.insert(0, "/home/ec2-user/backend")
        from retrieval_system import RetrievalComparison
        from filter_extractor import FilterExtractor

        _retrieval_system = RetrievalComparison()
        _filter_extractor = FilterExtractor()
        print("Retrieval system and filter extractor initialized")
    except Exception as e:
        print(f"Warning: Could not initialize retrieval system: {e}")


def get_bedrock():
    return _bedrock_runtime


def get_s3():
    return _s3_client


def get_retrieval_system():
    return _retrieval_system


def get_filter_extractor():
    return _filter_extractor
