output "alb_dns_name" {
  description = "ALB DNS name -- use as CNAME target in Cloudflare for app.domain.com"
  value       = aws_lb.app.dns_name
}

output "ecr_repository_url" {
  description = "ECR repository URL -- used by CI/CD to push Docker images"
  value       = aws_ecr_repository.app.repository_url
}

output "ecs_cluster_name" {
  description = "ECS cluster name -- used by CI/CD to update service"
  value       = aws_ecs_cluster.main.name
}

output "ecs_service_name" {
  description = "ECS service name -- used by CI/CD to force new deployment"
  value       = aws_ecs_service.app.name
}

output "secrets_manager_arn" {
  description = "Secrets Manager ARN -- populate with: aws secretsmanager put-secret-value"
  value       = aws_secretsmanager_secret.app_env.arn
}

output "cloudwatch_log_group" {
  description = "CloudWatch log group for container logs"
  value       = aws_cloudwatch_log_group.app.name
}

output "acm_certificate_validation" {
  description = "ACM DNS validation records -- add these as CNAME in Cloudflare"
  value = {
    for dvo in aws_acm_certificate.app.domain_validation_options : dvo.domain_name => {
      name  = dvo.resource_record_name
      type  = dvo.resource_record_type
      value = dvo.resource_record_value
    }
  }
}

# --- SES DNS records (add these to devme.ai DNS) ---

output "ses_verification_token" {
  description = "TXT record value -- add as TXT record for _amazonses.devme.ai"
  value       = aws_ses_domain_identity.main.verification_token
}

output "ses_dkim_tokens" {
  description = "DKIM CNAME records -- add 3 CNAMEs: <token>._domainkey.devme.ai -> <token>.dkim.amazonses.com"
  value       = aws_ses_domain_dkim.main.dkim_tokens
}

output "cognito_user_pool_id" {
  description = "Cognito User Pool ID"
  value       = aws_cognito_user_pool.main.id
}

output "cognito_client_id" {
  description = "Cognito App Client ID"
  value       = aws_cognito_user_pool_client.web.id
}

# --- SearXNG ---

output "searxng_ecr_repository_url" {
  description = "SearXNG ECR repository URL -- used by CI/CD to push Docker images"
  value       = aws_ecr_repository.searxng.repository_url
}

output "searxng_service_name" {
  description = "SearXNG ECS service name -- used by CI/CD to force new deployment"
  value       = aws_ecs_service.searxng.name
}

output "searxng_discovery_url" {
  description = "SearXNG internal URL via Cloud Map service discovery"
  value       = "http://searxng.${var.app_name}.local:8080"
}
