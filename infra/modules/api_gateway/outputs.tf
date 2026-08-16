output "webhook_url" {
  value = "${trimsuffix(aws_apigatewayv2_stage.default.invoke_url, "/")}/webhook"
}
