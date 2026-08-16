variable "name_prefix" {
  type        = string
  description = "Resource name prefix."
}

variable "sweep_function_arn" {
  type        = string
  description = "Daily sweep Lambda ARN."
}

variable "retry_consumer_function_arn" {
  type        = string
  description = "Retry consumer Lambda ARN."
}

variable "scheduler_role_arn" {
  type        = string
  description = "EventBridge Scheduler invocation role ARN."
}

variable "daily_schedule_expression" {
  type        = string
  description = "EventBridge schedule expression for the daily sweep."
  default     = "cron(0 5 * * ? *)"
}

variable "retry_schedule_expression" {
  type        = string
  description = "EventBridge schedule expression for retry polling."
  default     = "rate(2 minutes)"
}

variable "schedule_timezone" {
  type        = string
  description = "Timezone used by EventBridge Scheduler."
  default     = "Europe/Kyiv"
}
