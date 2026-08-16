variable "name_prefix" {
  type        = string
  description = "Resource name prefix."
}

variable "bot_function_name" {
  type        = string
  description = "Bot Lambda function name."
}

variable "bot_invoke_arn" {
  type        = string
  description = "Bot Lambda invoke ARN."
}
