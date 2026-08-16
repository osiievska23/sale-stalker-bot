variable "aws_region" {
  type        = string
  description = "AWS region for runtime resources."
  default     = "eu-central-1"
}

variable "project_name" {
  type        = string
  description = "Project name used in resource names."
  default     = "sale-stalker"
}

variable "environment_name" {
  type        = string
  description = "Environment name used in resource names."
  default     = "poc"
}

variable "bot_token_parameter_name" {
  type        = string
  description = "SSM parameter name for the Telegram bot token."
}

variable "webhook_secret_token_parameter_name" {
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

variable "backend_zip_path" {
  type        = string
  description = "Path to the backend Lambda ZIP artifact."
  default     = "../../../build/backend.zip"
}

variable "common_layer_zip_path" {
  type        = string
  description = "Path to the common Lambda layer ZIP artifact."
  default     = "../../../build/common-layer.zip"
}
