output "retry_queue_name" {
  value       = aws_sqs_queue.retry.name
  description = "Scrape retry queue name."
}

output "retry_queue_url" {
  value       = aws_sqs_queue.retry.url
  description = "Scrape retry queue URL."
}

output "retry_queue_arn" {
  value       = aws_sqs_queue.retry.arn
  description = "Scrape retry queue ARN."
}

output "dead_letter_queue_name" {
  value       = aws_sqs_queue.dead_letter.name
  description = "Scrape retry dead-letter queue name."
}

output "dead_letter_queue_url" {
  value       = aws_sqs_queue.dead_letter.url
  description = "Scrape retry dead-letter queue URL."
}

output "dead_letter_queue_arn" {
  value       = aws_sqs_queue.dead_letter.arn
  description = "Scrape retry dead-letter queue ARN."
}
