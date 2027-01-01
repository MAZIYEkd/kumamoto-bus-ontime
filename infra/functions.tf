locals {
  package = "${path.module}/../build/lambda.zip"
  # Made by infra/bootstrap. The deploy role can only create roles that carry it.
  boundary = "arn:aws:iam::${local.account_id}:policy/${local.name}-boundary"

  # Sizes: see "Measured" in docs/design.md.
  functions = {
    collector = {
      memory  = 256
      timeout = var.polls_per_run == 1 ? 20 : 50
      tmp     = 512
      env     = { POLLS_PER_RUN = tostring(var.polls_per_run) }
      retries = 0
      limit   = -1
    }
    rollup = {
      memory  = 2048
      timeout = 600
      tmp     = 1024
      env = {
        DUCKDB_MEMORY_MB = "1000"
        PUBLISH_HOURS    = "9,12,15,18,21"
        WINDOW_DAYS      = "56"
      }
      retries = 1
      limit   = -1
    }
    api = {
      memory  = 512
      timeout = 15
      tmp     = 512
      env     = {}
      retries = 0
      limit   = var.reserved_concurrency
    }
  }

  bucket_access = {
    collector = {
      read  = []
      write = ["raw/*"]
      list  = []
    }
    rollup = {
      read = ["raw/*", "archive/*", "stage/*", "tables/*", "timetable/*", "serve/*", "site/data/*"]
      write = [
        "archive/*", "stage/*", "tables/*", "timetable/*", "serve/*", "site/data/*"
      ]
      # Also turns "access denied" into "not found" for keys that don't exist yet.
      list = ["raw/*", "archive/*", "stage/*", "tables/*", "timetable/*", "serve/*", "site/data/*"]
    }
    api = {
      read  = ["serve/*", "site/data/*"]
      write = []
      list  = ["serve/*", "site/data/*"]
    }
  }
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.functions
  name              = "/aws/lambda/${local.name}-${each.key}"
  retention_in_days = var.log_days
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "fn" {
  for_each             = local.functions
  name                 = "${local.name}-fn-${each.key}"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume.json
  permissions_boundary = local.boundary
}

data "aws_iam_policy_document" "fn" {
  for_each = local.functions

  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.fn[each.key].arn}:*"]
  }

  dynamic "statement" {
    for_each = length(local.bucket_access[each.key].read) > 0 ? [1] : []
    content {
      sid       = "Read"
      actions   = ["s3:GetObject"]
      resources = [for p in local.bucket_access[each.key].read : "${aws_s3_bucket.data.arn}/${p}"]
    }
  }

  dynamic "statement" {
    for_each = length(local.bucket_access[each.key].write) > 0 ? [1] : []
    content {
      sid       = "Write"
      actions   = ["s3:PutObject"]
      resources = [for p in local.bucket_access[each.key].write : "${aws_s3_bucket.data.arn}/${p}"]
    }
  }

  dynamic "statement" {
    for_each = length(local.bucket_access[each.key].list) > 0 ? [1] : []
    content {
      sid       = "List"
      actions   = ["s3:ListBucket"]
      resources = [aws_s3_bucket.data.arn]
    }
  }
}

resource "aws_iam_role_policy" "fn" {
  for_each = local.functions
  name     = "access"
  role     = aws_iam_role.fn[each.key].id
  policy   = data.aws_iam_policy_document.fn[each.key].json
}

resource "aws_lambda_function" "fn" {
  for_each         = local.functions
  function_name    = "${local.name}-${each.key}"
  role             = aws_iam_role.fn[each.key].arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "busontime.handlers.${each.key}"
  filename         = local.package
  source_code_hash = filebase64sha256(local.package)
  memory_size      = each.value.memory
  timeout          = each.value.timeout

  reserved_concurrent_executions = each.value.limit

  ephemeral_storage {
    size = each.value.tmp
  }

  environment {
    variables = merge({ DATA_BUCKET = aws_s3_bucket.data.id }, each.value.env)
  }

  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy.fn]
}

# A late poll is worth nothing, and a second one would break the 30-second rule.
resource "aws_lambda_function_event_invoke_config" "fn" {
  for_each                     = { for k, v in local.functions : k => v if k != "api" }
  function_name                = aws_lambda_function.fn[each.key].function_name
  maximum_retry_attempts       = each.value.retries
  maximum_event_age_in_seconds = each.key == "collector" ? 60 : 3600
}
