# -----------------------------------------------------------------------------
# Lambda -- Cognito CustomMessage trigger
# Deployed in eu-north-1 (same region as the Cognito User Pool).
# -----------------------------------------------------------------------------

data "archive_file" "custom_message_lambda" {
  type        = "zip"
  source_dir  = "${path.module}/lambda/custom_message"
  output_path = "${path.module}/lambda/custom_message.zip"
}

resource "aws_iam_role" "lambda_custom_message" {
  name = "${var.app_name}-${var.environment}-cognito-custom-message"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_custom_message_logs" {
  role       = aws_iam_role.lambda_custom_message.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_lambda_function" "cognito_custom_message" {
  provider         = aws.cognito
  function_name    = "${var.app_name}-${var.environment}-cognito-custom-message"
  filename         = data.archive_file.custom_message_lambda.output_path
  source_code_hash = data.archive_file.custom_message_lambda.output_base64sha256
  handler          = "handler.handler"
  runtime          = "python3.12"
  role             = aws_iam_role.lambda_custom_message.arn
  timeout          = 5
}

resource "aws_lambda_permission" "cognito_custom_message" {
  provider      = aws.cognito
  statement_id  = "AllowCognitoInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.cognito_custom_message.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.main.arn
}
