variable "name_prefix" {
  type        = string
  description = "Resource name prefix."
}

variable "bot_role_arn" {
  type        = string
  description = "Bot Lambda execution role ARN."
}

variable "sweep_role_arn" {
  type        = string
  description = "Sweep Lambda execution role ARN."
}

variable "retry_role_arn" {
  type        = string
  description = "Retry consumer Lambda execution role ARN."
}

variable "backend_zip_path" {
  type        = string
  description = "Path to the ZIP containing all backend Lambda handlers."
}

variable "common_layer_zip_path" {
  type        = string
  description = "Path to the common Lambda dependency layer ZIP."
}

variable "bot_token_parameter_name" {
  type        = string
  description = "SSM parameter name for the Telegram bot token."
}

variable "webhook_secret_parameter_name" {
  type        = string
  description = "SSM parameter name for the Telegram webhook secret."
}

variable "scraper_base_url" {
  type        = string
  description = "Base URL of the externally hosted scraper service."
}

variable "scraper_auth_token_parameter_name" {
  type        = string
  description = "SSM parameter name for the scraper bearer token."
}

variable "retry_queue_url" {
  type        = string
  description = "Scrape retry SQS queue URL."
}

variable "dead_letter_queue_url" {
  type        = string
  description = "Scrape retry dead-letter SQS queue URL."
}

variable "dynamodb_table_prefix" {
  type        = string
  description = "DynamoDB table prefix."
}
