# -----------------------------------------------------------------------------
# Amazon SES -- domain verification for no-reply@devme.ai
# Must be in the same region as the Cognito User Pool (eu-north-1).
# -----------------------------------------------------------------------------

resource "aws_ses_domain_identity" "main" {
  provider = aws.cognito
  domain   = var.ses_domain
}

resource "aws_ses_domain_dkim" "main" {
  provider = aws.cognito
  domain   = aws_ses_domain_identity.main.domain
}
