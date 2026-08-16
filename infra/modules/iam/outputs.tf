output "bot_lambda_role_arn" {
  value = aws_iam_role.bot_lambda.arn
}

output "sweep_lambda_role_arn" {
  value = aws_iam_role.sweep_lambda.arn
}

output "retry_consumer_lambda_role_arn" {
  value = aws_iam_role.retry_consumer_lambda.arn
}

output "scheduler_role_arn" {
  value = aws_iam_role.scheduler.arn
}
