variable "aws_region" {
  description = "AWS region for all resources"
  type        = string
  default     = "us-east-1"
}

variable "app_name" {
  description = "Application name used for resource naming"
  type        = string
  default     = "decipher"
}

variable "environment" {
  description = "Environment name (prod, dev)"
  type        = string
  default     = "prod"
}

variable "container_port" {
  description = "Port the container listens on"
  type        = number
  default     = 80
}

variable "cpu" {
  description = "Fargate task CPU units (256 = 0.25 vCPU, 512 = 0.5, 1024 = 1, 2048 = 2)"
  type        = number
  default     = 1024
}

variable "memory" {
  description = "Fargate task memory in MB"
  type        = number
  default     = 2048
}

variable "desired_count" {
  description = "Number of Fargate tasks to run"
  type        = number
  default     = 1
}

variable "docker_image_tag" {
  description = "Docker image tag to deploy (updated by CI/CD)"
  type        = string
  default     = "latest"
}

variable "health_check_path" {
  description = "Health check endpoint path"
  type        = string
  default     = "/health"
}

variable "domain_name" {
  description = "Domain name for the application (e.g. decipher.devme.ai)"
  type        = string
  default     = "decipher.devme.ai"
}

# --- Cognito / SES ---

variable "cognito_region" {
  description = "AWS region where the Cognito User Pool lives"
  type        = string
  default     = "eu-north-1"
}

variable "cognito_user_pool_name" {
  description = "Name of the existing Cognito User Pool"
  type        = string
  default     = "User pool - gyigrw"
}

variable "ses_domain" {
  description = "Domain to verify in SES for sending Cognito emails"
  type        = string
  default     = "devme.ai"
}

variable "email_from" {
  description = "From address for Cognito emails (display name + address)"
  type        = string
  default     = "Decipher <no-reply@devme.ai>"
}
