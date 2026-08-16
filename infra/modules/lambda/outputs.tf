output "bot_function_name" {
  value = aws_lambda_function.bot.function_name
}

output "bot_function_arn" {
  value = aws_lambda_function.bot.arn
}

output "bot_invoke_arn" {
  value = aws_lambda_function.bot.invoke_arn
}

output "sweep_function_name" {
  value = aws_lambda_function.sweep.function_name
}

output "sweep_function_arn" {
  value = aws_lambda_function.sweep.arn
}

output "retry_consumer_function_name" {
  value = aws_lambda_function.retry_consumer.function_name
}

output "retry_consumer_function_arn" {
  value = aws_lambda_function.retry_consumer.arn
}
