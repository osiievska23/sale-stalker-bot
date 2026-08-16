resource "aws_sqs_queue" "retry" {
  name                      = "${var.name_prefix}-scrape-retry-requests"
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "dead_letter" {
  name                      = "${var.name_prefix}-scrape-retry-dead-letter"
  message_retention_seconds = 1209600
}
