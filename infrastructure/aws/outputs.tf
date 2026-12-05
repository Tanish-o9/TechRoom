output "ec2_instance_id" {
  description = "Staging EC2 instance ID (for AWS Systems Manager Session Manager)"
  value       = aws_instance.staging.id
}

output "elastic_ip" {
  description = "Staging Elastic IP address (point staging.<YOUR_DOMAIN> A record here)"
  value       = aws_eip.staging.public_ip
}

output "secrets_manager_arn" {
  description = "AWS Secrets Manager ARN for staging runtime environment"
  value       = aws_secretsmanager_secret.staging.arn
}

output "backup_s3_bucket" {
  description = "Encrypted S3 bucket for PostgreSQL and Qdrant backups"
  value       = aws_s3_bucket.backups.bucket
}

output "cloudwatch_log_group" {
  description = "CloudWatch Log Group for staging logs"
  value       = aws_cloudwatch_log_group.staging.name
}

output "github_deploy_role_arn" {
  description = "IAM Role ARN for GitHub Actions OIDC deployment (when enable_github_oidc = true)"
  value       = var.enable_github_oidc ? aws_iam_role.github_deploy[0].arn : ""
}
