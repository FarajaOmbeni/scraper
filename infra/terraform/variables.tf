variable "project_name" {
  description = "Lowercase name used to prefix AWS resources."
  type        = string
  default     = "jumia-crawler"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,23}$", var.project_name))
    error_message = "project_name must be 3-24 lowercase letters, digits, or hyphens."
  }
}

variable "aws_region" {
  description = "AWS region for the crawler stack."
  type        = string
  default     = "af-south-1"
}

variable "crawler_contact" {
  description = "Monitored email address or public URL included in the crawler user agent."
  type        = string

  validation {
    condition     = can(regex("@|^https?://", var.crawler_contact))
    error_message = "crawler_contact must be a monitored email address or HTTP(S) URL."
  }
}

variable "alert_email" {
  description = "Optional email address for SNS alerts. AWS requires subscription confirmation."
  type        = string
  default     = ""
}

variable "image_tag" {
  description = "Immutable crawler image tag already pushed to the ECR repository."
  type        = string
  default     = "latest"
}

variable "schedule_enabled" {
  description = "Enable only after the image and reviewed seed file have been uploaded."
  type        = bool
  default     = false
}

variable "schedule_expression" {
  description = "EventBridge Scheduler expression. Default is 03:00 Africa/Nairobi daily."
  type        = string
  default     = "cron(0 3 * * ? *)"
}

variable "use_fixed_egress" {
  description = "Route tasks through one NAT Gateway and Elastic IP. This adds continuous cost."
  type        = bool
  default     = false
}

variable "vpc_cidr" {
  description = "Private address range for the crawler VPC."
  type        = string
  default     = "10.42.0.0/16"
}

variable "database_name" {
  description = "PostgreSQL database name."
  type        = string
  default     = "market_data"
}

variable "database_username" {
  description = "PostgreSQL master username. Password is generated and managed by RDS."
  type        = string
  default     = "crawler_admin"
}

variable "database_instance_class" {
  description = "RDS instance class for the initial collector."
  type        = string
  default     = "db.t4g.micro"
}

variable "database_deletion_protection" {
  description = "Protect the database from accidental Terraform deletion."
  type        = bool
  default     = true
}

variable "artifact_retention_days" {
  description = "Days to retain compressed response evidence in S3."
  type        = number
  default     = 365

  validation {
    condition     = var.artifact_retention_days >= 30
    error_message = "artifact_retention_days must be at least 30."
  }
}

variable "requests_per_minute" {
  description = "Conservative per-domain request ceiling."
  type        = number
  default     = 15

  validation {
    condition     = var.requests_per_minute >= 1 && var.requests_per_minute <= 60
    error_message = "requests_per_minute must be between 1 and 60."
  }
}
