# -----------------------------------------------------------------------------
# Cognito User Pool -- imported from manually-created pool eu-north-1_ke6PRRqAv
#
# Import commands (run once):
#   terraform import aws_cognito_user_pool.main eu-north-1_ke6PRRqAv
#   terraform import aws_cognito_user_pool_domain.main eu-north-1ke6prrqav
#   terraform import aws_cognito_user_pool_client.web eu-north-1_ke6PRRqAv/719teq1lf9015behmc0gr06nms
# -----------------------------------------------------------------------------

resource "aws_cognito_user_pool" "main" {
  provider = aws.cognito
  name     = var.cognito_user_pool_name

  deletion_protection    = "ACTIVE"
  mfa_configuration      = "OFF"
  username_attributes    = ["email"]
  auto_verified_attributes = ["email"]

  username_configuration {
    case_sensitive = false
  }

  password_policy {
    minimum_length                   = 8
    require_uppercase                = true
    require_lowercase                = true
    require_numbers                  = true
    require_symbols                  = true
    temporary_password_validity_days = 7
  }

  admin_create_user_config {
    allow_admin_create_user_only = false
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
    recovery_mechanism {
      name     = "verified_phone_number"
      priority = 2
    }
  }

  verification_message_template {
    default_email_option = "CONFIRM_WITH_CODE"
  }

  email_configuration {
    email_sending_account  = "DEVELOPER"
    source_arn             = aws_ses_domain_identity.main.arn
    from_email_address     = var.email_from
  }

  lambda_config {
    custom_message = aws_lambda_function.cognito_custom_message.arn
  }

  schema {
    name                     = "given_name"
    attribute_data_type      = "String"
    required                 = true
    mutable                  = true
    string_attribute_constraints {
      min_length = "0"
      max_length = "2048"
    }
  }

  schema {
    name                     = "email"
    attribute_data_type      = "String"
    required                 = false
    mutable                  = true
    string_attribute_constraints {
      min_length = "0"
      max_length = "2048"
    }
  }

  lifecycle {
    ignore_changes = [schema]
  }

  tags = {
    Name = "${var.app_name}-${var.environment}-cognito"
  }
}

resource "aws_cognito_user_pool_domain" "main" {
  provider     = aws.cognito
  domain       = "eu-north-1ke6prrqav"
  user_pool_id = aws_cognito_user_pool.main.id
}

resource "aws_cognito_user_pool_client" "web" {
  provider     = aws.cognito
  name         = "decipher-login"
  user_pool_id = aws_cognito_user_pool.main.id

  refresh_token_validity = 5
  access_token_validity  = 60
  id_token_validity      = 60

  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "days"
  }

  explicit_auth_flows = [
    "ALLOW_REFRESH_TOKEN_AUTH",
    "ALLOW_USER_AUTH",
    "ALLOW_USER_SRP_AUTH",
  ]

  supported_identity_providers = ["COGNITO"]

  callback_urls = ["https://d1hwm54siqkb6u.cloudfront.net"]
  logout_urls   = []

  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["email", "openid", "phone"]
  allowed_oauth_flows_user_pool_client = true

  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true
  auth_session_validity         = 3
}
