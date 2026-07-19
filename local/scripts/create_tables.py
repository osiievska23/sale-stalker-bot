#!/usr/bin/env python3
"""
Create all DynamoDB tables for local development. Idempotent — skips tables that already exist.

Usage:
    DYNAMODB_ENDPOINT=http://localhost:8000 python local/scripts/create_tables.py
"""
import os
import sys

import boto3
from botocore.exceptions import ClientError

ENDPOINT = os.environ.get("DYNAMODB_ENDPOINT", "http://localhost:8000")
PREFIX = os.environ.get("DYNAMODB_TABLE_PREFIX", "local")
REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")

client = boto3.client(
    "dynamodb",
    endpoint_url=ENDPOINT,
    region_name=REGION,
    aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "local"),
    aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "local"),
)

TABLES = [
    {
        "TableName": f"{PREFIX}-users",
        "AttributeDefinitions": [
            {"AttributeName": "telegram_user_id", "AttributeType": "S"},
            {"AttributeName": "username", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "telegram_user_id", "KeyType": "HASH"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "GSI-username",
                "KeySchema": [{"AttributeName": "username", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        "BillingMode": "PAY_PER_REQUEST",
    },
    {
        "TableName": f"{PREFIX}-items",
        "AttributeDefinitions": [
            {"AttributeName": "telegram_user_id", "AttributeType": "S"},
            {"AttributeName": "item_id", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "telegram_user_id", "KeyType": "HASH"},
            {"AttributeName": "item_id", "KeyType": "RANGE"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "GSI1-item_id",
                "KeySchema": [{"AttributeName": "item_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        "BillingMode": "PAY_PER_REQUEST",
    },
    {
        "TableName": f"{PREFIX}-monitorings",
        "AttributeDefinitions": [
            {"AttributeName": "item_id", "AttributeType": "S"},
            {"AttributeName": "shop_id", "AttributeType": "S"},
            {"AttributeName": "telegram_user_id", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "item_id", "KeyType": "HASH"},
            {"AttributeName": "shop_id", "KeyType": "RANGE"},
        ],
        "GlobalSecondaryIndexes": [
            {
                "IndexName": "GSI-telegram_user_id",
                "KeySchema": [{"AttributeName": "telegram_user_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        "BillingMode": "PAY_PER_REQUEST",
    },
    {
        "TableName": f"{PREFIX}-conversation_state",
        "AttributeDefinitions": [
            {"AttributeName": "telegram_user_id", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "telegram_user_id", "KeyType": "HASH"},
        ],
        "BillingMode": "PAY_PER_REQUEST",
    },
    {
        "TableName": f"{PREFIX}-shops",
        "AttributeDefinitions": [
            {"AttributeName": "domain", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "domain", "KeyType": "HASH"},
        ],
        "BillingMode": "PAY_PER_REQUEST",
    },
    {
        "TableName": f"{PREFIX}-price_history",
        "AttributeDefinitions": [
            {"AttributeName": "item_id", "AttributeType": "S"},
            {"AttributeName": "checked_at_shop_id", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "item_id", "KeyType": "HASH"},
            {"AttributeName": "checked_at_shop_id", "KeyType": "RANGE"},
        ],
        "BillingMode": "PAY_PER_REQUEST",
    },
]

TTL_TABLES = {f"{PREFIX}-conversation_state": "ttl"}


def main() -> None:
    for table_def in TABLES:
        name = table_def["TableName"]
        try:
            client.create_table(**table_def)
            if name in TTL_TABLES:
                client.update_time_to_live(
                    TableName=name,
                    TimeToLiveSpecification={
                        "Enabled": True,
                        "AttributeName": TTL_TABLES[name],
                    },
                )
            print(f"Created table: {name}")
        except ClientError as e:
            if e.response["Error"]["Code"] == "ResourceInUseException":
                print(f"Table already exists, skipping: {name}")
            else:
                print(f"ERROR creating {name}: {e}", file=sys.stderr)
                sys.exit(1)


if __name__ == "__main__":
    main()
