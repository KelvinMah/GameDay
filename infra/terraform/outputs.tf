output "app_url" {
  value = "http://${aws_eip.app.public_ip}"
}

output "instance_id" {
  description = "Set as the EC2_INSTANCE_ID GitHub variable."
  value       = aws_instance.app.id
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

output "ecr_repository_name" {
  description = "Set as the ECR_REPOSITORY GitHub variable."
  value       = aws_ecr_repository.app.name
}

output "artifacts_bucket" {
  description = "Set as the ARTIFACTS_BUCKET GitHub variable."
  value       = aws_s3_bucket.artifacts.id
}

output "deploy_role_arn" {
  description = "Set as the AWS_DEPLOY_ROLE_ARN GitHub secret."
  value       = aws_iam_role.deploy.arn
}

output "health_alarm_name" {
  description = "Set as the HEALTH_ALARM_NAME GitHub variable."
  value       = aws_cloudwatch_metric_alarm.health_check_failed.alarm_name
}

output "chaos_token_parameter" {
  value = aws_ssm_parameter.chaos_token.name
}

output "dashboard_url" {
  value = "https://${var.region}.console.aws.amazon.com/cloudwatch/home?region=${var.region}#dashboards:name=${aws_cloudwatch_dashboard.main.dashboard_name}"
}

output "github_variables" {
  description = "Everything the GitHub workflows need, in one block."
  value = {
    AWS_REGION        = var.region
    ECR_REPOSITORY    = aws_ecr_repository.app.name
    EC2_INSTANCE_ID   = aws_instance.app.id
    ARTIFACTS_BUCKET  = aws_s3_bucket.artifacts.id
    HEALTH_ALARM_NAME = aws_cloudwatch_metric_alarm.health_check_failed.alarm_name
    APP_URL           = "http://${aws_eip.app.public_ip}"
    ECR_REGISTRY      = split("/", aws_ecr_repository.app.repository_url)[0]
    CHAOS_TOKEN_PARAM = aws_ssm_parameter.chaos_token.name
  }
}
