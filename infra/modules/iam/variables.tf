variable "name_prefix" {
  type        = string
  description = "Resource name prefix."
}

variable "aws_region" {
  type        = string
  description = "AWS region."
}

variable "dynamodb_table_arns" {
  type        = list(string)
  description = "DynamoDB table ARNs ordered as users, items, monitorings, conversation state, shops, price history."
}

variable "dynamodb_table_index_arns" {
  type        = list(string)
  description = "DynamoDB table index ARNs ordered as users, items, monitorings."
}

variable "bot_token_parameter_arn" {
  type        = string
  description = "SSM parameter ARN for the Telegram bot token."
}

variable "webhook_secret_parameter_arn" {
  type        = string
  description = "SSM parameter ARN for the Telegram webhook secret."
}

variable "scraper_auth_token_parameter_arn" {
  type        = string
  description = "SSM parameter ARN for the scraper bearer token."
}

variable "retry_queue_arn" {
  type        = string
  description = "Scrape retry SQS queue ARN."
}

variable "dead_letter_queue_arn" {
  type        = string
  description = "Scrape retry dead-letter SQS queue ARN."
}

variable "sweep_function_arn" {
  type        = string
  description = "Sweep Lambda ARN for scheduler permissions."
}

variable "retry_consumer_function_arn" {
  type        = string
  description = "Retry consumer Lambda ARN for scheduler permissions."
}
