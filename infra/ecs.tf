resource "aws_ecs_cluster" "main" {
  name = "${var.app_name}-${var.environment}"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }

  tags = {
    Name = "${var.app_name}-${var.environment}"
  }
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/ecs/${var.app_name}-${var.environment}"
  retention_in_days = 30

  tags = {
    Name = "${var.app_name}-${var.environment}"
  }
}

resource "aws_ecs_task_definition" "app" {
  family                   = "${var.app_name}-${var.environment}"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = var.cpu
  memory                   = var.memory
  execution_role_arn       = aws_iam_role.ecs_task_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  container_definitions = jsonencode([
    {
      name  = "${var.app_name}-app"
      image = "${aws_ecr_repository.app.repository_url}:${var.docker_image_tag}"

      portMappings = [
        {
          containerPort = var.container_port
          hostPort      = var.container_port
          protocol      = "tcp"
        }
      ]

      secrets = [
        { name = "GROQ_API_KEY", valueFrom = "${aws_secretsmanager_secret.app_env.arn}:GROQ_API_KEY::" },
        { name = "PINECONE_API_KEY", valueFrom = "${aws_secretsmanager_secret.app_env.arn}:PINECONE_API_KEY::" },
        { name = "COGNITO_USER_POOL_ID", valueFrom = "${aws_secretsmanager_secret.app_env.arn}:COGNITO_USER_POOL_ID::" },
        { name = "COGNITO_CLIENT_ID", valueFrom = "${aws_secretsmanager_secret.app_env.arn}:COGNITO_CLIENT_ID::" },
      ]

      environment = [
        { name = "AWS_REGION", value = var.aws_region },
        { name = "S3_BUCKET", value = "usaid-processed-files" },
        { name = "S3_PREFIX", value = "docs/" },
        { name = "S3_METADATA_PREFIX", value = "metadata/" },
        { name = "UPLOAD_BUCKET", value = "usaid-processed-files" },
        { name = "PROPOSAL_BUCKET", value = "i4di-proposals" },
        { name = "DENSE_INDEX_NAME", value = "usaid-dense-prod" },
        { name = "SPARSE_INDEX_NAME", value = "usaid-sparse-prod" },
        { name = "METADATA_INDEX_NAME", value = "usaid-metadata-prod" },
        { name = "ANALYSIS_INDEX_NAME", value = "document-analysis" },
        { name = "ANALYSIS_INDEX_HOST", value = "https://document-analysis-ycflunf.svc.aped-4627-b74a.pinecone.io" },
        { name = "GROQ_MODEL", value = "llama-3.3-70b-versatile" },
        { name = "NOVA_MODEL_ID", value = "us.amazon.nova-pro-v1:0" },
        { name = "CONTEXTUAL_RETRIEVAL_ENABLED", value = "true" },
        { name = "CONTEXTUAL_ENABLE_CACHING", value = "true" },
        { name = "MAX_FILES_TO_PROCESS", value = "0" },
        { name = "S3_TRACKER_KEY", value = "index_tracker/processed_files.json" },
        { name = "USE_NEW_MEL_GENERATION", value = "false" },
        { name = "CONVERSATIONS_TABLE", value = aws_dynamodb_table.conversations.name },
        { name = "MEL_PLANS_TABLE", value = aws_dynamodb_table.mel_plans.name },
        { name = "SEARXNG_URL", value = "http://searxng.${var.app_name}.local:8080" },
        { name = "USE_AGENT_CHAT", value = "true" },
      ]

      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.app.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }

      essential = true
    }
  ])

  tags = {
    Name = "${var.app_name}-${var.environment}"
  }
}

resource "aws_ecs_service" "app" {
  name            = "${var.app_name}-${var.environment}-service"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.app.arn
  desired_count   = var.desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.fargate.id]
    assign_public_ip = true
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.app.arn
    container_name   = "${var.app_name}-app"
    container_port   = var.container_port
  }

  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200

  depends_on = [aws_lb_listener.http]

  lifecycle {
    ignore_changes = [task_definition]
  }

  tags = {
    Name = "${var.app_name}-${var.environment}-service"
  }
}
