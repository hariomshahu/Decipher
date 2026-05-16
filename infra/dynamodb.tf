resource "aws_dynamodb_table" "conversations" {
  name         = "decipher-conversations-prod"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "user_id"
  range_key    = "conversation_id"

  attribute {
    name = "user_id"
    type = "S"
  }

  attribute {
    name = "conversation_id"
    type = "S"
  }

  attribute {
    name = "updated_at"
    type = "S"
  }

  global_secondary_index {
    name            = "updated_at-index"
    hash_key        = "user_id"
    range_key       = "updated_at"
    projection_type = "ALL"
  }

  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  tags = {
    Name        = "decipher-conversations-prod"
    Environment = var.environment
  }
}

resource "aws_dynamodb_table" "mel_plans" {
  name         = "decipher-mel-plans-prod"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "user_id"
  range_key    = "plan_id"

  attribute {
    name = "user_id"
    type = "S"
  }

  attribute {
    name = "plan_id"
    type = "S"
  }

  attribute {
    name = "updated_at"
    type = "S"
  }

  global_secondary_index {
    name            = "updated_at-index"
    hash_key        = "user_id"
    range_key       = "updated_at"
    projection_type = "ALL"
  }

  tags = {
    Name        = "decipher-mel-plans-prod"
    Environment = var.environment
  }
}
