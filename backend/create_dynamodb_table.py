#!/usr/bin/env python3
"""
One-time DynamoDB table creation for conversation persistence.

Usage:
    python create_dynamodb_table.py

Idempotent -- safe to run multiple times.
"""

import os
import sys

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv()

AWS_REGION = os.getenv("AWS_REGION", "eu-north-1")
TABLE_NAME = os.getenv("CONVERSATIONS_TABLE", "decipher-conversations")


def create_table():
    dynamodb = boto3.client("dynamodb", region_name=AWS_REGION)

    try:
        dynamodb.describe_table(TableName=TABLE_NAME)
        print(f"Table '{TABLE_NAME}' already exists.")
        return
    except ClientError as e:
        if e.response["Error"]["Code"] != "ResourceNotFoundException":
            raise

    print(f"Creating table '{TABLE_NAME}' in {AWS_REGION}...")
    dynamodb.create_table(
        TableName=TABLE_NAME,
        KeySchema=[
            {"AttributeName": "user_id", "KeyType": "HASH"},
            {"AttributeName": "conversation_id", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "user_id", "AttributeType": "S"},
            {"AttributeName": "conversation_id", "AttributeType": "S"},
            {"AttributeName": "updated_at", "AttributeType": "S"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "updated_at-index",
                "KeySchema": [
                    {"AttributeName": "user_id", "KeyType": "HASH"},
                    {"AttributeName": "updated_at", "KeyType": "RANGE"},
                ],
                "Projection": {
                    "ProjectionType": "INCLUDE",
                    "NonKeyAttributes": ["title", "created_at", "message_count"],
                },
            }
        ],
        BillingMode="PAY_PER_REQUEST",
        Tags=[
            {"Key": "Project", "Value": "decipher"},
            {"Key": "Component", "Value": "chat-history"},
        ],
    )

    waiter = dynamodb.get_waiter("table_exists")
    waiter.wait(TableName=TABLE_NAME)
    print(f"Table '{TABLE_NAME}' created successfully.")

    dynamodb.update_time_to_live(
        TableName=TABLE_NAME,
        TimeToLiveSpecification={
            "Enabled": True,
            "AttributeName": "ttl",
        },
    )
    print("TTL enabled on 'ttl' attribute (set per-item to auto-expire old conversations).")


if __name__ == "__main__":
    try:
        create_table()
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
