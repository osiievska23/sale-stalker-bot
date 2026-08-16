output "table_arns" {
  value = [
    aws_dynamodb_table.users.arn,
    aws_dynamodb_table.items.arn,
    aws_dynamodb_table.monitorings.arn,
    aws_dynamodb_table.conversation_state.arn,
    aws_dynamodb_table.shops.arn,
    aws_dynamodb_table.price_history.arn,
  ]
}

output "table_index_arns" {
  value = [
    "${aws_dynamodb_table.users.arn}/index/*",
    "${aws_dynamodb_table.items.arn}/index/*",
    "${aws_dynamodb_table.monitorings.arn}/index/*",
  ]
}
