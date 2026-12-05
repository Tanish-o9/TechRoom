variable "aws_region" {
  description = "AWS region for TechRoom staging deployment"
  type        = string
  default     = "ap-south-1"
}

variable "environment" {
  description = "Deployment environment name"
  type        = string
  default     = "staging"
}

variable "vpc_cidr" {
  description = "CIDR block for the staging VPC"
  type        = string
  default     = "10.70.0.0/16"
}

variable "public_subnet_cidr" {
  description = "CIDR block for the public subnet"
  type        = string
  default     = "10.70.1.0/24"
}

variable "instance_type" {
  description = "EC2 instance type for sustained 4 vCPU / 16 GB RAM staging workload"
  type        = string
  default     = "m6i.xlarge"
}

variable "ebs_volume_size_gb" {
  description = "Encrypted gp3 root EBS volume size in GB (100-150 GB recommended)"
  type        = number
  default     = 120

  validation {
    condition     = var.ebs_volume_size_gb >= 100 && var.ebs_volume_size_gb <= 500
    error_message = "ebs_volume_size_gb must be between 100 and 500 GB."
  }
}

variable "backup_retention_days" {
  description = "Number of days to retain staging backups in S3"
  type        = number
  default     = 30
}

variable "log_retention_days" {
  description = "CloudWatch log group retention in days"
  type        = number
  default     = 14
}

variable "secret_name" {
  description = "AWS Secrets Manager secret name for staging runtime configuration"
  type        = string
  default     = "techroom/staging/env"
}

variable "enable_github_oidc" {
  description = "Create IAM OIDC provider & deploy role for GitHub Actions"
  type        = bool
  default     = false
}

variable "github_repo" {
  description = "GitHub repository allowed to assume the OIDC deploy role (owner/repo)"
  type        = string
  default     = "Tanish-o9/TechRoom"
}
