locals {
  common_environment = {
    BOT_TOKEN_PARAMETER_NAME          = var.bot_token_parameter_name
    SCRAPER_BASE_URL                  = var.scraper_base_url
    SCRAPER_AUTH_TOKEN_PARAMETER_NAME = var.scraper_auth_token_parameter_name
    DYNAMODB_TABLE_PREFIX             = var.dynamodb_table_prefix
  }
}

resource "aws_cloudwatch_log_group" "bot" {
  name              = "/aws/lambda/${var.name_prefix}-bot"
  retention_in_days = 30
}

resource "aws_cloudwatch_log_group" "sweep" {
  name              = "/aws/lambda/${var.name_prefix}-sweep"
  retention_in_days = 30
}

resource "aws_cloudwatch_log_group" "retry_consumer" {
  name              = "/aws/lambda/${var.name_prefix}-retry-consumer"
  retention_in_days = 30
}

resource "aws_lambda_layer_version" "common" {
  filename            = var.common_layer_zip_path
  layer_name          = "${var.name_prefix}-common"
  compatible_runtimes = ["python3.12"]
  source_code_hash    = try(filebase64sha256(var.common_layer_zip_path), null)
}

resource "aws_lambda_function" "bot" {
  function_name    = "${var.name_prefix}-bot"
  role             = var.bot_role_arn
  filename         = var.backend_zip_path
  handler          = "bot_handler.handler.lambda_handler"
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  memory_size      = 256
  timeout          = 120
  source_code_hash = try(filebase64sha256(var.backend_zip_path), null)
  layers           = [aws_lambda_layer_version.common.arn]

  environment {
    variables = merge(local.common_environment, {
      WEBHOOK_SECRET_TOKEN_PARAMETER_NAME = var.webhook_secret_parameter_name
      SQS_RETRY_QUEUE_URL                 = var.retry_queue_url
    })
  }

  depends_on = [aws_cloudwatch_log_group.bot]
}

resource "aws_lambda_function" "sweep" {
  function_name    = "${var.name_prefix}-sweep"
  role             = var.sweep_role_arn
  filename         = var.backend_zip_path
  handler          = "sweep.handler.lambda_handler"
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  memory_size      = 256
  timeout          = 300
  source_code_hash = try(filebase64sha256(var.backend_zip_path), null)
  layers           = [aws_lambda_layer_version.common.arn]

  reserved_concurrent_executions = 1

  environment {
    variables = merge(local.common_environment, {
      SQS_RETRY_QUEUE_URL = var.retry_queue_url
    })
  }

  depends_on = [aws_cloudwatch_log_group.sweep]
}

resource "aws_lambda_function" "retry_consumer" {
  function_name    = "${var.name_prefix}-retry-consumer"
  role             = var.retry_role_arn
  filename         = var.backend_zip_path
  handler          = "retry_consumer.handler.lambda_handler"
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  memory_size      = 256
  timeout          = 60
  source_code_hash = try(filebase64sha256(var.backend_zip_path), null)
  layers           = [aws_lambda_layer_version.common.arn]

  environment {
    variables = merge(local.common_environment, {
      SQS_RETRY_QUEUE_URL       = var.retry_queue_url
      SQS_DEAD_LETTER_QUEUE_URL = var.dead_letter_queue_url
    })
  }

  depends_on = [aws_cloudwatch_log_group.retry_consumer]
}
