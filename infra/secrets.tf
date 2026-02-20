resource "aws_secretsmanager_secret" "app_env" {
  name        = "${var.app_name}-${var.environment}/env"
  description = "Environment variables for ${var.app_name} ${var.environment} ECS tasks"

  tags = {
    Name = "${var.app_name}-${var.environment}-env"
  }
}

# Populate the secret with initial values after creation:
#
#   aws secretsmanager put-secret-value \
#     --secret-id decipher-prod/env \
#     --secret-string '{
#       "GROQ_API_KEY": "your-groq-key",
#       "PINECONE_API_KEY": "your-pinecone-key",
#       "COGNITO_USER_POOL_ID": "your-pool-id",
#       "COGNITO_CLIENT_ID": "your-client-id"
#     }'
