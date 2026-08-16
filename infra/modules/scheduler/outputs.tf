output "daily_sweep_schedule_name" {
  value = aws_scheduler_schedule.daily_sweep.name
}

output "retry_consumer_schedule_name" {
  value = aws_scheduler_schedule.retry_consumer.name
}
