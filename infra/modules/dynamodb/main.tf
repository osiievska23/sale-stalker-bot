locals {
  durable_tables = toset(["users", "items", "monitorings", "shops", "price_history"])
}

resource "aws_dynamodb_table" "users" {
  name         = "${var.name_prefix}-users"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "telegram_user_id"

  attribute {
    name = "telegram_user_id"
    type = "S"
  }

  attribute {
    name = "username"
    type = "S"
  }

  global_secondary_index {
    name            = "GSI-username"
    hash_key        = "username"
    projection_type = "ALL"
  }

  point_in_time_recovery {
    enabled = true
  }

  deletion_protection_enabled = true
}

resource "aws_dynamodb_table" "items" {
  name         = "${var.name_prefix}-items"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "telegram_user_id"
  range_key    = "item_id"

  attribute {
    name = "telegram_user_id"
    type = "S"
  }

  attribute {
    name = "item_id"
    type = "S"
  }

  global_secondary_index {
    name            = "GSI1-item_id"
    hash_key        = "item_id"
    projection_type = "ALL"
  }

  point_in_time_recovery {
    enabled = true
  }

  deletion_protection_enabled = true
}

resource "aws_dynamodb_table" "monitorings" {
  name         = "${var.name_prefix}-monitorings"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "item_id"
  range_key    = "shop_id"

  attribute {
    name = "item_id"
    type = "S"
  }

  attribute {
    name = "shop_id"
    type = "S"
  }

  attribute {
    name = "telegram_user_id"
    type = "S"
  }

  global_secondary_index {
    name            = "GSI-telegram_user_id"
    hash_key        = "telegram_user_id"
    projection_type = "ALL"
  }

  point_in_time_recovery {
    enabled = true
  }

  deletion_protection_enabled = true
}

resource "aws_dynamodb_table" "conversation_state" {
  name         = "${var.name_prefix}-conversation_state"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "telegram_user_id"

  attribute {
    name = "telegram_user_id"
    type = "S"
  }

  ttl {
    attribute_name = "ttl"
    enabled        = true
  }
}

resource "aws_dynamodb_table" "shops" {
  name         = "${var.name_prefix}-shops"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "domain"

  attribute {
    name = "domain"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  deletion_protection_enabled = true
}

resource "aws_dynamodb_table" "price_history" {
  name         = "${var.name_prefix}-price_history"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "item_id"
  range_key    = "checked_at_shop_id"

  attribute {
    name = "item_id"
    type = "S"
  }

  attribute {
    name = "checked_at_shop_id"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  deletion_protection_enabled = true
}
