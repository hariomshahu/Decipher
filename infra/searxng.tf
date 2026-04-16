# ──────────────────────────────────────────────────
#  SearXNG — self-hosted meta-search engine
#  Runs as a separate Fargate service, discoverable
#  by the app via Cloud Map (Service Connect).
# ──────────────────────────────────────────────────

# --- ECR Repository ---

resource "aws_ecr_repository" "searxng" {
  name                 = "${var.app_name}-searxng"
  image_tag_mutability = "MUTABLE"
  force_delete         = false

  image_scanning_configuration {
    scan_on_push = false
  }
}

resource "aws_ecr_lifecycle_policy" "searxng" {
  repository = aws_ecr_repository.searxng.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Keep last 5 images"
        selection = {
          tagStatus   = "any"
          countType   = "imageCountMoreThan"
          countNumber = 5
        }
        action = {
          type = "expire"
        }
      }
    ]
  })
}

# --- Cloud Map Namespace (private DNS for service discovery) ---

resource "aws_service_discovery_private_dns_namespace" "main" {
  name        = "${var.app_name}.local"
  description = "Private DNS namespace for ${var.app_name} service discovery"
  vpc         = data.aws_vpc.default.id

  tags = {
    Name = "${var.app_name}-${var.environment}-namespace"
  }
}

resource "aws_service_discovery_service" "searxng" {
  name = "searxng"

  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.main.id

    dns_records {
      ttl  = 10
      type = "A"
    }

    routing_policy = "MULTIVALUE"
  }

  health_check_custom_config {
    failure_threshold = 1
  }

  tags = {
    Name = "${var.app_name}-${var.environment}-searxng-discovery"
  }
}

# --- Security Group ---

resource "aws_security_group" "searxng" {
  name        = "${var.app_name}-${var.environment}-searxng-sg"
  description = "Allow traffic from app Fargate tasks to SearXNG on port 8080"
  vpc_id      = data.aws_vpc.default.id

  ingress {
    description     = "SearXNG from app tasks"
    from_port       = 8080
    to_port         = 8080
    protocol        = "tcp"
    security_groups = [aws_security_group.fargate.id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${var.app_name}-${var.environment}-searxng-sg"
  }
}

# --- CloudWatch Log Group ---

resource "aws_cloudwatch_log_group" "searxng" {
  name              = "/ecs/${var.app_name}-${var.environment}-searxng"
  retention_in_days = 14

  tags = {
    Name = "${var.app_name}-${var.environment}-searxng"
  }
}

# --- ECS Task Definition ---

resource "aws_ecs_task_definition" "searxng" {
  family                   = "${var.app_name}-${var.environment}-searxng"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.ecs_task_execution.arn

  container_definitions = jsonencode([
    {
      name  = "searxng"
      image = "${aws_ecr_repository.searxng.repository_url}:latest"

      portMappings = [
        {
          containerPort = 8080
          hostPort      = 8080
          protocol      = "tcp"
        }
      ]

      healthCheck = {
        command     = ["CMD-SHELL", "wget --spider -q http://localhost:8080/healthz || exit 1"]
        interval    = 30
        timeout     = 5
        retries     = 3
        startPeriod = 30
      }

      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.searxng.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "ecs"
        }
      }

      essential = true
    }
  ])

  tags = {
    Name = "${var.app_name}-${var.environment}-searxng"
  }
}

# --- ECS Service ---

resource "aws_ecs_service" "searxng" {
  name            = "${var.app_name}-${var.environment}-searxng"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.searxng.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.searxng.id]
    assign_public_ip = true
  }

  service_registries {
    registry_arn = aws_service_discovery_service.searxng.arn
  }

  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200

  lifecycle {
    ignore_changes = [task_definition]
  }

  tags = {
    Name = "${var.app_name}-${var.environment}-searxng"
  }
}
