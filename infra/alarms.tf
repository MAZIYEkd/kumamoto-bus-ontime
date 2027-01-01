locals {
  # Whether there is an address is no secret.
  mail = nonsensitive(var.alert_email != "") ? 1 : 0
}

resource "aws_sns_topic" "alerts" {
  name = "${local.name}-alerts"
}

# AWS sends a confirmation mail first. Nothing arrives before its link is opened.
resource "aws_sns_topic_subscription" "email" {
  count     = local.mail
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# One per operator. Missing data breaches too, so it also fires when the collector itself
# has stopped.
resource "aws_cloudwatch_metric_alarm" "stale_feed" {
  for_each            = toset(["sankobus", "toshibus", "dentetsu", "kumabus"])
  alarm_name          = "${local.name}-stale-${each.key}"
  alarm_description   = "No fresh data from ${each.key} for 15 minutes."
  namespace           = "KumaBus"
  metric_name         = "FeedAge_${each.key}"
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 3
  comparison_operator = "GreaterThanThreshold"
  threshold           = 300
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "failing" {
  for_each            = { rollup = 1, api = 5 }
  alarm_name          = "${local.name}-${each.key}-failing"
  alarm_description   = "${each.key}: ${each.value} or more failed runs within an hour. Timeouts count."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = aws_lambda_function.fn[each.key].function_name }
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = each.value
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_budgets_budget" "monthly" {
  count        = local.mail
  name         = "${local.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}
