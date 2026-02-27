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
