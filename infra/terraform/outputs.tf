output "ecr_repository_url" {
  description = "Push the crawler image to this repository before enabling the schedule."
  value       = aws_ecr_repository.crawler.repository_url
}

output "data_bucket" {
  description = "Bucket containing the reviewed seed and compressed artifacts."
  value       = aws_s3_bucket.data.id
}

output "seed_uri" {
  description = "Upload the reviewed URL file to this exact URI."
  value       = "s3://${aws_s3_bucket.data.id}/${local.seed_key}"
}

output "ecs_cluster_name" {
  value = aws_ecs_cluster.crawler.name
}

output "task_definition_arn" {
  value = aws_ecs_task_definition.crawler.arn
}

output "aws_cli_network_configuration" {
  description = "Pass this JSON directly to aws ecs run-task --network-configuration."
  value = jsonencode({
    awsvpcConfiguration = {
      subnets        = local.task_subnet_ids
      securityGroups = [aws_security_group.task.id]
      assignPublicIp = local.task_assign_public_ip ? "ENABLED" : "DISABLED"
    }
  })
}

output "schedule_name" {
  value = aws_scheduler_schedule.crawler.name
}

output "alert_topic_arn" {
  value = aws_sns_topic.alerts.arn
}

output "fixed_egress_ip" {
  description = "Crawler egress IP when use_fixed_egress=true; otherwise null."
  value       = var.use_fixed_egress ? aws_eip.crawler[0].public_ip : null
}
