output "webhook_url" {
  value       = module.api_gateway.webhook_url
  description = "Telegram webhook URL."
}

output "bot_function_name" {
  value       = module.lambda.bot_function_name
  description = "Bot Lambda function name."
}

output "sweep_function_name" {
  value       = module.lambda.sweep_function_name
  description = "Daily sweep Lambda function name."
}

output "retry_consumer_function_name" {
  value       = module.lambda.retry_consumer_function_name
  description = "Retry consumer Lambda function name."
}

output "daily_sweep_schedule_name" {
  value       = module.scheduler.daily_sweep_schedule_name
  description = "Daily sweep schedule name."
}

output "retry_consumer_schedule_name" {
  value       = module.scheduler.retry_consumer_schedule_name
  description = "Retry consumer schedule name."
}

output "retry_queue_name" {
  value       = module.sqs.retry_queue_name
  description = "Scrape retry SQS queue name."
}

output "retry_queue_url" {
  value       = module.sqs.retry_queue_url
  description = "Scrape retry SQS queue URL."
}

output "retry_queue_arn" {
  value       = module.sqs.retry_queue_arn
  description = "Scrape retry SQS queue ARN."
}

output "dead_letter_queue_name" {
  value       = module.sqs.dead_letter_queue_name
  description = "Scrape retry dead-letter SQS queue name."
}

output "dead_letter_queue_url" {
  value       = module.sqs.dead_letter_queue_url
  description = "Scrape retry dead-letter SQS queue URL."
}

output "dead_letter_queue_arn" {
  value       = module.sqs.dead_letter_queue_arn
  description = "Scrape retry dead-letter SQS queue ARN."
}
