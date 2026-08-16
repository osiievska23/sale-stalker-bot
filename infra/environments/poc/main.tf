data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  name_prefix           = "${var.project_name}-${var.environment_name}"
  dynamodb_table_prefix = local.name_prefix
  ssm_parameter_prefix  = "arn:${data.aws_partition.current.partition}:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter/"

  bot_function_arn            = "arn:${data.aws_partition.current.partition}:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${local.name_prefix}-bot"
  sweep_function_arn          = "arn:${data.aws_partition.current.partition}:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${local.name_prefix}-sweep"
  retry_consumer_function_arn = "arn:${data.aws_partition.current.partition}:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${local.name_prefix}-retry-consumer"
}

module "dynamodb" {
  source      = "../../modules/dynamodb"
  name_prefix = local.name_prefix
}

module "sqs" {
  source = "../../modules/sqs"

  name_prefix = local.name_prefix
}

module "iam" {
  source = "../../modules/iam"

  name_prefix                      = local.name_prefix
  aws_region                       = var.aws_region
  dynamodb_table_arns              = module.dynamodb.table_arns
  dynamodb_table_index_arns        = module.dynamodb.table_index_arns
  bot_token_parameter_arn          = "${local.ssm_parameter_prefix}${trimprefix(var.bot_token_parameter_name, "/")}"
  webhook_secret_parameter_arn     = "${local.ssm_parameter_prefix}${trimprefix(var.webhook_secret_token_parameter_name, "/")}"
  scraper_auth_token_parameter_arn = "${local.ssm_parameter_prefix}${trimprefix(var.scraper_auth_token_parameter_name, "/")}"
  retry_queue_arn                  = module.sqs.retry_queue_arn
  dead_letter_queue_arn            = module.sqs.dead_letter_queue_arn
  sweep_function_arn               = local.sweep_function_arn
  retry_consumer_function_arn      = local.retry_consumer_function_arn
}

module "lambda" {
  source = "../../modules/lambda"

  name_prefix                       = local.name_prefix
  bot_role_arn                      = module.iam.bot_lambda_role_arn
  sweep_role_arn                    = module.iam.sweep_lambda_role_arn
  retry_role_arn                    = module.iam.retry_consumer_lambda_role_arn
  backend_zip_path                  = var.backend_zip_path
  common_layer_zip_path             = var.common_layer_zip_path
  bot_token_parameter_name          = var.bot_token_parameter_name
  webhook_secret_parameter_name     = var.webhook_secret_token_parameter_name
  scraper_base_url                  = var.scraper_base_url
  scraper_auth_token_parameter_name = var.scraper_auth_token_parameter_name
  retry_queue_url                   = module.sqs.retry_queue_url
  dead_letter_queue_url             = module.sqs.dead_letter_queue_url
  dynamodb_table_prefix             = local.dynamodb_table_prefix
}

module "api_gateway" {
  source = "../../modules/api_gateway"

  name_prefix       = local.name_prefix
  bot_function_name = module.lambda.bot_function_name
  bot_invoke_arn    = module.lambda.bot_invoke_arn
}

module "scheduler" {
  source = "../../modules/scheduler"

  name_prefix                 = local.name_prefix
  sweep_function_arn          = module.lambda.sweep_function_arn
  retry_consumer_function_arn = module.lambda.retry_consumer_function_arn
  scheduler_role_arn          = module.iam.scheduler_role_arn
}
