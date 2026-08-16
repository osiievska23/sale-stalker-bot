from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from shared.config import settings
from shared.models import AvailabilityStatus, ConversationState, ConversationStep, Item, Monitoring, Price, PriceHistoryEntry, User

# boto3 returns DynamoDB Numbers as Decimal; ensure consistent rounding context.
import decimal
decimal.getcontext().rounding = ROUND_HALF_UP


def get_dynamodb_resource():
    kwargs: dict = {
        "region_name": os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION", "us-east-1"),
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


# ── Shop Registry ─────────────────────────────────────────────────────────────

def get_or_create_shop_by_domain(domain: str, shop_name: str) -> str:
    """Return a stable shop_id for this domain, creating a registry entry if needed.

    Using domain (e.g. "citrus.ua") as the unique key ensures that all items
    monitored from the same shop share one shop_id, preventing duplicate rows.
    The conditional put + re-fetch handles the rare concurrent-creation race.
    """
    table = _table("shops")
    item = table.get_item(Key={"domain": domain}).get("Item")
    if item:
        return item["shop_id"]
    shop_id = str(uuid.uuid4())
    try:
        table.put_item(
            Item={"domain": domain, "shop_id": shop_id, "shop_name": shop_name},
            ConditionExpression="attribute_not_exists(#d)",
            ExpressionAttributeNames={"#d": "domain"},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            item = table.get_item(Key={"domain": domain}).get("Item", {})
            return item["shop_id"]
        raise
    return shop_id


# ── Monitoring Repository ──────────────────────────────────────────────────────

def _monitoring_to_record(monitoring: Monitoring) -> dict:
    record: dict = {
        "shop_id": monitoring.shop_id,
        "item_id": monitoring.item_id,
        "telegram_user_id": monitoring.telegram_user_id,
        "shop_name": monitoring.shop_name,
        "product_url": monitoring.product_url,
        "availability_status": monitoring.availability_status.value,
    }
    if monitoring.current_price is not None:
        record["current_price"] = {
            "amount": monitoring.current_price.amount,
            "currency": monitoring.current_price.currency,
        }
    if monitoring.created_at is not None:
        record["created_at"] = monitoring.created_at.isoformat()
    if monitoring.updated_at is not None:
        record["updated_at"] = monitoring.updated_at.isoformat()
    if monitoring.created_by is not None:
        record["created_by"] = monitoring.created_by
    if monitoring.updated_by is not None:
        record["updated_by"] = monitoring.updated_by
    return record


def create_monitoring(monitoring: Monitoring) -> None:
    now = datetime.now(timezone.utc).isoformat()
    record = _monitoring_to_record(monitoring)
    if "created_at" not in record:
        record["created_at"] = now
    if "updated_at" not in record:
        record["updated_at"] = now
    _table("monitorings").put_item(Item=record)


def get_monitorings_for_item(item_id: str) -> list[Monitoring]:
    response = _table("monitorings").query(
        KeyConditionExpression=Key("item_id").eq(item_id)
    )
    return [Monitoring(**rec) for rec in response.get("Items", [])]


def get_all_monitorings_for_user(telegram_user_id: str) -> list[tuple[str, str, str]]:
    item_names = {item.item_id: item.name for item in get_items_for_user(telegram_user_id)}
    response = _table("monitorings").query(
        IndexName="GSI-telegram_user_id",
        KeyConditionExpression=Key("telegram_user_id").eq(telegram_user_id),
    )
    return [
        (m["item_id"], item_names[m["item_id"]], m["product_url"])
        for m in response.get("Items", [])
        if m["item_id"] in item_names
    ]


def update_monitoring(monitoring: Monitoring) -> None:
    now = datetime.now(timezone.utc).isoformat()
    update_parts = [
        "shop_name = :sn",
        "product_url = :pu",
        "availability_status = :as",
        "updated_at = :ua",
    ]
    expr_values: dict = {
        ":sn": monitoring.shop_name,
        ":pu": monitoring.product_url,
        ":as": monitoring.availability_status.value,
        ":ua": now,
    }
    if monitoring.current_price is not None:
        update_parts.append("current_price = :cp")
        expr_values[":cp"] = {
            "amount": monitoring.current_price.amount,
            "currency": monitoring.current_price.currency,
        }
    _table("monitorings").update_item(
        Key={"item_id": monitoring.item_id, "shop_id": monitoring.shop_id},
        UpdateExpression="SET " + ", ".join(update_parts),
        ExpressionAttributeValues=expr_values,
    )


def delete_monitoring(item_id: str, shop_id: str) -> None:
    _table("monitorings").delete_item(Key={"item_id": item_id, "shop_id": shop_id})


def scan_all_monitorings() -> list[Monitoring]:
    table = _table("monitorings")
    items: list[dict] = []
    response = table.scan()
    items.extend(response.get("Items", []))
    while "LastEvaluatedKey" in response:
        response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response.get("Items", []))
    return [Monitoring(**rec) for rec in items]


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


# ── Price History Repository ───────────────────────────────────────────────────

def put_price_history(entry: PriceHistoryEntry) -> None:
    record: dict = {
        "item_id": entry.item_id,
        "checked_at_shop_id": entry.checked_at_shop_id,
        "shop_id": entry.shop_id,
        "shop_name": entry.shop_name,
        "change_type": entry.change_type,
        "availability_status": entry.availability_status.value,
    }
    if entry.old_price is not None:
        record["old_price"] = {"amount": entry.old_price.amount, "currency": entry.old_price.currency}
    if entry.new_price is not None:
        record["new_price"] = {"amount": entry.new_price.amount, "currency": entry.new_price.currency}
    _table("price_history").put_item(Item=record)


def get_price_history(item_id: str, limit: int = 10) -> list[PriceHistoryEntry]:
    response = _table("price_history").query(
        KeyConditionExpression=Key("item_id").eq(item_id),
        ScanIndexForward=False,
        Limit=limit,
    )
    entries = []
    for rec in response.get("Items", []):
        old_p = Price(**rec["old_price"]) if "old_price" in rec else None
        new_p = Price(**rec["new_price"]) if "new_price" in rec else None
        entries.append(PriceHistoryEntry(
            item_id=rec["item_id"],
            checked_at_shop_id=rec["checked_at_shop_id"],
            shop_id=rec["shop_id"],
            shop_name=rec["shop_name"],
            change_type=rec["change_type"],
            old_price=old_p,
            new_price=new_p,
            availability_status=AvailabilityStatus(rec.get("availability_status", "UNKNOWN")),
        ))
    return entries
