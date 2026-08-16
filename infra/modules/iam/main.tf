data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "scheduler_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

data "aws_caller_identity" "current" {}

resource "aws_iam_role" "bot_lambda" {
  name               = "${var.name_prefix}-bot-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role" "sweep_lambda" {
  name               = "${var.name_prefix}-sweep-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role" "retry_consumer_lambda" {
  name               = "${var.name_prefix}-retry-consumer-lambda"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.name_prefix}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_assume_role.json
}

locals {
  lambda_basic_policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"

  monitor_table_arns = [
    var.dynamodb_table_arns[1],
    var.dynamodb_table_arns[2],
    var.dynamodb_table_arns[4],
    var.dynamodb_table_arns[5],
  ]

  monitor_index_arns = [
    var.dynamodb_table_index_arns[1],
    var.dynamodb_table_index_arns[2],
  ]

  all_lambda_roles = {
    bot            = aws_iam_role.bot_lambda.name
    sweep          = aws_iam_role.sweep_lambda.name
    retry_consumer = aws_iam_role.retry_consumer_lambda.name
  }
}

resource "aws_iam_role_policy_attachment" "lambda_basic" {
  for_each   = local.all_lambda_roles
  role       = each.value
  policy_arn = local.lambda_basic_policy_arn
}

data "aws_iam_policy_document" "bot" {
  statement {
    actions = [
      "dynamodb:DeleteItem",
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:Query",
      "dynamodb:Scan",
      "dynamodb:UpdateItem",
    ]
    resources = concat(var.dynamodb_table_arns, var.dynamodb_table_index_arns)
  }

  statement {
    actions = [
      "ssm:GetParameter",
    ]
    resources = [
      var.bot_token_parameter_arn,
      var.webhook_secret_parameter_arn,
      var.scraper_auth_token_parameter_arn,
    ]
  }

  statement {
    actions   = ["sqs:SendMessage"]
    resources = [var.retry_queue_arn]
  }
}

resource "aws_iam_role_policy" "bot" {
  name   = "${var.name_prefix}-bot"
  role   = aws_iam_role.bot_lambda.id
  policy = data.aws_iam_policy_document.bot.json
}

data "aws_iam_policy_document" "sweep" {
  statement {
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:Query",
      "dynamodb:Scan",
      "dynamodb:UpdateItem",
    ]
    resources = concat(local.monitor_table_arns, local.monitor_index_arns)
  }

  statement {
    actions = ["ssm:GetParameter"]
    resources = [
      var.bot_token_parameter_arn,
      var.scraper_auth_token_parameter_arn,
    ]
  }

  statement {
    actions   = ["sqs:SendMessage"]
    resources = [var.retry_queue_arn]
  }
}

resource "aws_iam_role_policy" "sweep" {
  name   = "${var.name_prefix}-sweep"
  role   = aws_iam_role.sweep_lambda.id
  policy = data.aws_iam_policy_document.sweep.json
}

data "aws_iam_policy_document" "retry_consumer" {
  statement {
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:Query",
      "dynamodb:Scan",
      "dynamodb:UpdateItem",
    ]
    resources = concat(local.monitor_table_arns, local.monitor_index_arns)
  }

  statement {
    actions = ["ssm:GetParameter"]
    resources = [
      var.bot_token_parameter_arn,
      var.scraper_auth_token_parameter_arn,
    ]
  }

  statement {
    actions = [
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ReceiveMessage",
    ]
    resources = [var.retry_queue_arn]
  }

  statement {
    actions = ["sqs:SendMessage"]
    resources = [
      var.retry_queue_arn,
      var.dead_letter_queue_arn,
    ]
  }
}

resource "aws_iam_role_policy" "retry_consumer" {
  name   = "${var.name_prefix}-retry-consumer"
  role   = aws_iam_role.retry_consumer_lambda.id
  policy = data.aws_iam_policy_document.retry_consumer.json
}

data "aws_iam_policy_document" "scheduler" {
  statement {
    actions = ["lambda:InvokeFunction"]
    resources = [
      var.sweep_function_arn,
      var.retry_consumer_function_arn,
    ]
  }
}

resource "aws_iam_role_policy" "scheduler" {
  name   = "${var.name_prefix}-scheduler"
  role   = aws_iam_role.scheduler.id
  policy = data.aws_iam_policy_document.scheduler.json
}
