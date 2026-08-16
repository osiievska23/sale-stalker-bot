resource "aws_scheduler_schedule" "daily_sweep" {
  name                         = "${var.name_prefix}-daily-sweep"
  schedule_expression          = var.daily_schedule_expression
  schedule_expression_timezone = var.schedule_timezone

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = var.sweep_function_arn
    role_arn = var.scheduler_role_arn
    input    = jsonencode({})
  }
}

resource "aws_scheduler_schedule" "retry_consumer" {
  name                         = "${var.name_prefix}-retry-consumer"
  schedule_expression          = var.retry_schedule_expression
  schedule_expression_timezone = var.schedule_timezone

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = var.retry_consumer_function_arn
    role_arn = var.scheduler_role_arn
    input    = jsonencode({})
  }
}
