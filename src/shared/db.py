from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

import boto3
from boto3.dynamodb.conditions import Key

from shared.config import settings
from shared.models import ConversationState, ConversationStep, Item, Shop, User

# boto3 returns DynamoDB Numbers as Decimal; ensure consistent rounding context.
import decimal
decimal.getcontext().rounding = ROUND_HALF_UP


def get_dynamodb_resource():
    kwargs: dict = {
        "region_name": os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
    }
    if settings.DYNAMODB_ENDPOINT:
        kwargs["endpoint_url"] = settings.DYNAMODB_ENDPOINT
    return boto3.resource("dynamodb", **kwargs)


def _table(name: str):
    prefix = settings.DYNAMODB_TABLE_PREFIX
    full_name = f"{prefix}-{name}" if prefix else name
    return get_dynamodb_resource().Table(full_name)


def upsert_user(user: User) -> None:
    now = datetime.now(timezone.utc).isoformat()
    registered_at = user.registered_at.isoformat() if user.registered_at else now

    _table("users").update_item(
        Key={"telegram_user_id": user.telegram_user_id},
        UpdateExpression=(
            "SET username = :username, first_name = :first_name, "
            "last_seen_at = :last_seen_at, "
            "registered_at = if_not_exists(registered_at, :registered_at)"
        ),
        ExpressionAttributeValues={
            ":username": user.username,
            ":first_name": user.first_name,
            ":last_seen_at": now,
            ":registered_at": registered_at,
        },
    )


def get_user(telegram_user_id: str) -> User | None:
    response = _table("users").get_item(Key={"telegram_user_id": telegram_user_id})
    item = response.get("Item")
    if item is None:
        return None
    return User(**item)


# ── Item Repository ───────────────────────────────────────────────────────────

def create_item(item: Item) -> None:
    now = datetime.now(timezone.utc).isoformat()
    record: dict = {
        "item_id": item.item_id,
        "telegram_user_id": item.telegram_user_id,
        "name": item.name,
        "created_at": item.created_at.isoformat() if item.created_at else now,
        "updated_at": item.updated_at.isoformat() if item.updated_at else now,
    }
    if item.created_by is not None:
        record["created_by"] = item.created_by
    if item.updated_by is not None:
        record["updated_by"] = item.updated_by
    _table("items").put_item(Item=record)


def get_items_for_user(telegram_user_id: str) -> list[Item]:
    response = _table("items").query(
        KeyConditionExpression=Key("telegram_user_id").eq(telegram_user_id)
    )
    return [Item(**rec) for rec in response.get("Items", [])]


def get_item(telegram_user_id: str, item_id: str) -> Item | None:
    response = _table("items").get_item(
        Key={"telegram_user_id": telegram_user_id, "item_id": item_id}
    )
    rec = response.get("Item")
    return Item(**rec) if rec is not None else None


def update_item(item: Item) -> None:
    now = datetime.now(timezone.utc).isoformat()
    update_parts = ["#name = :name", "updated_at = :ua"]
    expr_values: dict = {":name": item.name, ":ua": now}
    if item.last_manual_check_at is not None:
        update_parts.append("last_manual_check_at = :lmca")
        expr_values[":lmca"] = item.last_manual_check_at.isoformat()
    _table("items").update_item(
        Key={"telegram_user_id": item.telegram_user_id, "item_id": item.item_id},
        UpdateExpression="SET " + ", ".join(update_parts),
        ExpressionAttributeNames={"#name": "name"},
        ExpressionAttributeValues=expr_values,
    )


def delete_item(telegram_user_id: str, item_id: str) -> None:
    _table("items").delete_item(
        Key={"telegram_user_id": telegram_user_id, "item_id": item_id}
    )


# ── Shop Repository ───────────────────────────────────────────────────────────

def _shop_to_record(shop: Shop) -> dict:
    record: dict = {
        "shop_id": shop.shop_id,
        "item_id": shop.item_id,
        "shop_name": shop.shop_name,
        "product_url": shop.product_url,
        "availability_status": shop.availability_status.value,
    }
    if shop.current_price is not None:
        record["current_price"] = {
            "amount": shop.current_price.amount,
            "currency": shop.current_price.currency,
        }
    if shop.created_at is not None:
        record["created_at"] = shop.created_at.isoformat()
    if shop.updated_at is not None:
        record["updated_at"] = shop.updated_at.isoformat()
    if shop.created_by is not None:
        record["created_by"] = shop.created_by
    if shop.updated_by is not None:
        record["updated_by"] = shop.updated_by
    return record


def create_shop(shop: Shop) -> None:
    now = datetime.now(timezone.utc).isoformat()
    record = _shop_to_record(shop)
    if "created_at" not in record:
        record["created_at"] = now
    if "updated_at" not in record:
        record["updated_at"] = now
    _table("shops").put_item(Item=record)


def get_shops_for_item(item_id: str) -> list[Shop]:
    response = _table("shops").query(
        KeyConditionExpression=Key("item_id").eq(item_id)
    )
    return [Shop(**rec) for rec in response.get("Items", [])]


def get_all_shops_for_user(telegram_user_id: str) -> list[tuple[str, str, str]]:
    result = []
    for item in get_items_for_user(telegram_user_id):
        for shop in get_shops_for_item(item.item_id):
            result.append((item.item_id, item.name, shop.product_url))
    return result


def update_shop(shop: Shop) -> None:
    now = datetime.now(timezone.utc).isoformat()
    update_parts = [
        "shop_name = :sn",
        "product_url = :pu",
        "availability_status = :as",
        "updated_at = :ua",
    ]
    expr_values: dict = {
        ":sn": shop.shop_name,
        ":pu": shop.product_url,
        ":as": shop.availability_status.value,
        ":ua": now,
    }
    if shop.current_price is not None:
        update_parts.append("current_price = :cp")
        expr_values[":cp"] = {
            "amount": shop.current_price.amount,
            "currency": shop.current_price.currency,
        }
    _table("shops").update_item(
        Key={"item_id": shop.item_id, "shop_id": shop.shop_id},
        UpdateExpression="SET " + ", ".join(update_parts),
        ExpressionAttributeValues=expr_values,
    )


def delete_shop(item_id: str, shop_id: str) -> None:
    _table("shops").delete_item(Key={"item_id": item_id, "shop_id": shop_id})


# ── ConversationState Repository ──────────────────────────────────────────────

def get_state(telegram_user_id: str) -> ConversationState | None:
    response = _table("conversation_state").get_item(
        Key={"telegram_user_id": telegram_user_id}
    )
    item = response.get("Item")
    if item is None:
        return None
    item["context"] = json.loads(item["context"])
    return ConversationState(**item)


def put_state(state: ConversationState) -> None:
    ttl = int(time.time()) + 1800
    _table("conversation_state").put_item(Item={
        "telegram_user_id": state.telegram_user_id,
        "step": state.step.value,
        "context": json.dumps(state.context),
        "ttl": ttl,
    })


def delete_state(telegram_user_id: str) -> None:
    _table("conversation_state").delete_item(
        Key={"telegram_user_id": telegram_user_id}
    )
