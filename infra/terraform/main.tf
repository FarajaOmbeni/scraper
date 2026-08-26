data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

data "aws_iam_policy_document" "ecs_tasks_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

locals {
  availability_zones = slice(data.aws_availability_zones.available.names, 0, 2)
  data_bucket_name   = "${var.project_name}-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
  seed_key           = "seeds/jumia-reviewed-urls.txt"
  common_environment = [
    { name = "CRAWLER_ARTIFACT_BUCKET", value = aws_s3_bucket.data.id },
    { name = "CRAWLER_ARTIFACT_PREFIX", value = "artifacts" },
    { name = "CRAWLER_OBJECT_STORE_REGION", value = var.aws_region },
    { name = "CRAWLER_SEED_URI", value = "s3://${aws_s3_bucket.data.id}/${local.seed_key}" },
    { name = "CRAWLER_CONTACT", value = var.crawler_contact },
    { name = "CRAWLER_LIVE_FETCH_ENABLED", value = "true" },
    { name = "CRAWLER_REQUESTS_PER_MINUTE", value = tostring(var.requests_per_minute) },
    { name = "CRAWLER_CONCURRENT_REQUESTS_PER_DOMAIN", value = "1" },
    { name = "CRAWLER_DB_HOST", value = aws_db_instance.crawler.address },
    { name = "CRAWLER_DB_PORT", value = tostring(aws_db_instance.crawler.port) },
    { name = "CRAWLER_DB_NAME", value = var.database_name },
    { name = "CRAWLER_DB_USER", value = var.database_username },
  ]
  task_subnet_ids       = var.use_fixed_egress ? aws_subnet.private[*].id : aws_subnet.public[*].id
  task_assign_public_ip = var.use_fixed_egress ? false : true
}

resource "aws_vpc" "crawler" {
  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  enable_dns_support   = true
  tags                 = { Name = "${var.project_name}-vpc" }
}

resource "aws_internet_gateway" "crawler" {
  vpc_id = aws_vpc.crawler.id
  tags   = { Name = "${var.project_name}-igw" }
}

resource "aws_subnet" "public" {
  count                   = 2
  vpc_id                  = aws_vpc.crawler.id
  availability_zone       = local.availability_zones[count.index]
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, count.index)
  map_public_ip_on_launch = true
  tags                    = { Name = "${var.project_name}-public-${count.index + 1}" }
}

resource "aws_subnet" "private" {
  count             = 2
  vpc_id            = aws_vpc.crawler.id
  availability_zone = local.availability_zones[count.index]
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, count.index + 10)
  tags              = { Name = "${var.project_name}-private-${count.index + 1}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.crawler.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.crawler.id
  }
  tags = { Name = "${var.project_name}-public" }
}

resource "aws_route_table_association" "public" {
  count          = 2
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

resource "aws_eip" "crawler" {
  count  = var.use_fixed_egress ? 1 : 0
  domain = "vpc"
  tags   = { Name = "${var.project_name}-egress" }
}

resource "aws_nat_gateway" "crawler" {
  count         = var.use_fixed_egress ? 1 : 0
  allocation_id = aws_eip.crawler[0].id
  subnet_id     = aws_subnet.public[0].id
  depends_on    = [aws_internet_gateway.crawler]
  tags          = { Name = "${var.project_name}-nat" }
}

resource "aws_route_table" "private" {
  count  = var.use_fixed_egress ? 1 : 0
  vpc_id = aws_vpc.crawler.id
  route {
    cidr_block     = "0.0.0.0/0"
    nat_gateway_id = aws_nat_gateway.crawler[0].id
  }
  tags = { Name = "${var.project_name}-private" }
}

resource "aws_route_table_association" "private" {
  count          = var.use_fixed_egress ? 2 : 0
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private[0].id
}

resource "aws_security_group" "task" {
  name        = "${var.project_name}-task"
  description = "Outbound-only crawler tasks"
  vpc_id      = aws_vpc.crawler.id

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "database" {
  name        = "${var.project_name}-database"
  description = "PostgreSQL access only from crawler tasks"
  vpc_id      = aws_vpc.crawler.id

  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.task.id]
  }
}

resource "aws_db_subnet_group" "crawler" {
  name       = var.project_name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "crawler" {
  identifier                   = var.project_name
  engine                       = "postgres"
  instance_class               = var.database_instance_class
  allocated_storage            = 20
  max_allocated_storage        = 100
  storage_type                 = "gp3"
  storage_encrypted            = true
  db_name                      = var.database_name
  username                     = var.database_username
  manage_master_user_password  = true
  db_subnet_group_name         = aws_db_subnet_group.crawler.name
  vpc_security_group_ids       = [aws_security_group.database.id]
  publicly_accessible          = false
  multi_az                     = false
  backup_retention_period      = 7
  auto_minor_version_upgrade   = true
  apply_immediately            = true
  deletion_protection          = var.database_deletion_protection
  skip_final_snapshot          = !var.database_deletion_protection
  final_snapshot_identifier    = var.database_deletion_protection ? "${var.project_name}-final" : null
  performance_insights_enabled = false
}

resource "aws_s3_bucket" "data" {
  bucket = local.data_bucket_name
}

resource "aws_s3_bucket_versioning" "data" {
  bucket = aws_s3_bucket.data.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket                  = aws_s3_bucket.data.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    id     = "artifact-retention"
    status = "Enabled"
    filter { prefix = "artifacts/" }
    expiration { days = var.artifact_retention_days }
    noncurrent_version_expiration { noncurrent_days = 30 }
  }
}

resource "aws_ecr_repository" "crawler" {
  name                 = var.project_name
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration { scan_on_push = true }
  encryption_configuration { encryption_type = "AES256" }
}

resource "aws_cloudwatch_log_group" "crawler" {
  name              = "/ecs/${var.project_name}"
  retention_in_days = 30
}

resource "aws_ecs_cluster" "crawler" {
  name = var.project_name
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_iam_role" "task_execution" {
  name               = "${var.project_name}-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

resource "aws_iam_role_policy_attachment" "task_execution" {
  role       = aws_iam_role.task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

data "aws_iam_policy_document" "task_execution_secret" {
  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_db_instance.crawler.master_user_secret[0].secret_arn]
  }
}

resource "aws_iam_role_policy" "task_execution_secret" {
  name   = "database-secret"
  role   = aws_iam_role.task_execution.id
  policy = data.aws_iam_policy_document.task_execution_secret.json
}

resource "aws_iam_role" "task" {
  name               = "${var.project_name}-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

data "aws_iam_policy_document" "task_data" {
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.data.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["seeds/*", "artifacts/*"]
    }
  }
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.data.arn}/${local.seed_key}"]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${aws_s3_bucket.data.arn}/artifacts/*"]
  }
}

resource "aws_iam_role_policy" "task_data" {
  name   = "crawler-data"
  role   = aws_iam_role.task.id
  policy = data.aws_iam_policy_document.task_data.json
}

resource "aws_ecs_task_definition" "crawler" {
  family                   = var.project_name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([{
    name        = "crawler"
    image       = "${aws_ecr_repository.crawler.repository_url}:${var.image_tag}"
    essential   = true
    command     = ["run-scheduled"]
    environment = local.common_environment
    secrets = [{
      name      = "CRAWLER_DB_PASSWORD"
      valueFrom = "${aws_db_instance.crawler.master_user_secret[0].secret_arn}:password::"
    }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.crawler.name
        awslogs-region        = var.aws_region
        awslogs-stream-prefix = "crawler"
      }
    }
  }])
}

resource "aws_sqs_queue" "scheduler_dlq" {
  name                      = "${var.project_name}-scheduler-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

data "aws_iam_policy_document" "scheduler_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.project_name}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_assume.json
}

data "aws_iam_policy_document" "scheduler" {
  statement {
    actions   = ["ecs:RunTask"]
    resources = [aws_ecs_task_definition.crawler.arn]
    condition {
      test     = "ArnEquals"
      variable = "ecs:cluster"
      values   = [aws_ecs_cluster.crawler.arn]
    }
  }
  statement {
    actions = ["iam:PassRole"]
    resources = [
      aws_iam_role.task.arn,
      aws_iam_role.task_execution.arn,
    ]
  }
  statement {
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.scheduler_dlq.arn]
  }
}

resource "aws_iam_role_policy" "scheduler" {
  name   = "run-crawler"
  role   = aws_iam_role.scheduler.id
  policy = data.aws_iam_policy_document.scheduler.json
}

resource "aws_scheduler_schedule" "crawler" {
  name                         = "${var.project_name}-daily"
  state                        = var.schedule_enabled ? "ENABLED" : "DISABLED"
  schedule_expression          = var.schedule_expression
  schedule_expression_timezone = "Africa/Nairobi"

  flexible_time_window { mode = "OFF" }

  target {
    arn      = aws_ecs_cluster.crawler.arn
    role_arn = aws_iam_role.scheduler.arn
    dead_letter_config { arn = aws_sqs_queue.scheduler_dlq.arn }
    retry_policy {
      maximum_event_age_in_seconds = 3600
      maximum_retry_attempts       = 2
    }
    ecs_parameters {
      task_definition_arn = aws_ecs_task_definition.crawler.arn
      launch_type         = "FARGATE"
      platform_version    = "LATEST"
      task_count          = 1
      network_configuration {
        assign_public_ip = local.task_assign_public_ip
        security_groups  = [aws_security_group.task.id]
        subnets          = local.task_subnet_ids
      }
    }
  }
}

resource "aws_sns_topic" "alerts" {
  name              = "${var.project_name}-alerts"
  kms_master_key_id = "alias/aws/sns"
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alert_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

data "aws_iam_policy_document" "alert_topic" {
  statement {
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com", "cloudwatch.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
  statement {
    sid       = "OwnerControl"
    actions   = ["sns:*"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "AWS"
      identifiers = ["arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
  }
}

resource "aws_sns_topic_policy" "alerts" {
  arn    = aws_sns_topic.alerts.arn
  policy = data.aws_iam_policy_document.alert_topic.json
}

resource "aws_cloudwatch_log_metric_filter" "health_alert" {
  name           = "${var.project_name}-health-alert"
  log_group_name = aws_cloudwatch_log_group.crawler.name
  pattern        = "CRAWL_HEALTH_ALERT"
  metric_transformation {
    name      = "CrawlFailures"
    namespace = "JumiaCrawler"
    value     = "1"
  }
}

resource "aws_cloudwatch_log_metric_filter" "runner_alert" {
  name           = "${var.project_name}-runner-alert"
  log_group_name = aws_cloudwatch_log_group.crawler.name
  pattern        = "SCHEDULED_CRAWL_UNHEALTHY"
  metric_transformation {
    name      = "CrawlFailures"
    namespace = "JumiaCrawler"
    value     = "1"
  }
}

resource "aws_cloudwatch_metric_alarm" "crawl_failure" {
  alarm_name          = "${var.project_name}-crawl-failure"
  alarm_description   = "A scheduled crawl emitted an unhealthy marker."
  namespace           = "JumiaCrawler"
  metric_name         = "CrawlFailures"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "scheduler_dlq" {
  alarm_name          = "${var.project_name}-scheduler-dlq"
  alarm_description   = "EventBridge Scheduler exhausted retries and wrote to its DLQ."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.scheduler_dlq.name }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_event_rule" "task_failed" {
  name        = "${var.project_name}-task-failed"
  description = "Crawler task stopped with a non-zero essential-container exit code."
  event_pattern = jsonencode({
    source      = ["aws.ecs"]
    detail-type = ["ECS Task State Change"]
    detail = {
      clusterArn = [aws_ecs_cluster.crawler.arn]
      lastStatus = ["STOPPED"]
      containers = { exitCode = [{ anything-but = 0 }] }
    }
  })
}

resource "aws_cloudwatch_event_target" "task_failed" {
  rule = aws_cloudwatch_event_rule.task_failed.name
  arn  = aws_sns_topic.alerts.arn
}

resource "aws_cloudwatch_dashboard" "crawler" {
  dashboard_name = var.project_name
  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric", x = 0, y = 0, width = 12, height = 6,
        properties = {
          title   = "Crawler failures", region = var.aws_region, stat = "Sum", period = 300,
          metrics = [["JumiaCrawler", "CrawlFailures"]]
        }
      },
      {
        type = "metric", x = 12, y = 0, width = 12, height = 6,
        properties = {
          title   = "Scheduler DLQ", region = var.aws_region, stat = "Maximum", period = 300,
          metrics = [["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", aws_sqs_queue.scheduler_dlq.name]]
        }
      }
    ]
  })
}
