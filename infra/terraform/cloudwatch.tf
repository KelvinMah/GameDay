# ================================================================ logs
resource "aws_cloudwatch_log_group" "app" {
  name              = "/${var.project}/${var.environment}/app"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "host" {
  name              = "/${var.project}/${var.environment}/host"
  retention_in_days = var.log_retention_days
}

# The app logs JSON lines with a numeric "status"; count server errors.
resource "aws_cloudwatch_log_metric_filter" "http_5xx" {
  name           = "${local.name}-http-5xx"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "{ $.status >= 500 }"
  metric_transformation {
    name          = "Http5xx"
    namespace     = local.metric_ns
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_log_metric_filter" "chaos_events" {
  name           = "${local.name}-chaos-events"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "{ $.msg = \"chaos action\" }"
  metric_transformation {
    name          = "ChaosEvents"
    namespace     = local.metric_ns
    value         = "1"
    default_value = "0"
  }
}

# ======================================================== notifications
resource "aws_sns_topic" "alarms" {
  name = "${local.name}-alarms"
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alarm_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

# =============================================================== alarms
locals {
  instance_dims = { InstanceId = aws_instance.app.id }
  alarm_actions = [aws_sns_topic.alarms.arn]
}

# Published every minute by the on-host watchdog (1 = /health failed).
# The deploy workflow also watches this alarm during its bake period and
# rolls back automatically if it fires.
resource "aws_cloudwatch_metric_alarm" "health_check_failed" {
  alarm_name          = "${local.name}-health-check-failed"
  alarm_description   = "GameDay /health failing on the host. Watchdog restarts, then rolls back."
  namespace           = local.metric_ns
  metric_name         = "HealthCheckFailed"
  dimensions          = local.instance_dims
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  # No data means the watchdog itself is dead; treat that as a failure.
  treat_missing_data = "breaching"
  alarm_actions      = local.alarm_actions
  ok_actions         = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "rollback_performed" {
  alarm_name          = "${local.name}-rollback-performed"
  alarm_description   = "An automated rollback happened (deploy gate or watchdog)."
  namespace           = local.metric_ns
  metric_name         = "Rollback"
  dimensions          = local.instance_dims
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "http_5xx" {
  alarm_name          = "${local.name}-http-5xx"
  alarm_description   = "Server errors from the GameDay API."
  namespace           = local.metric_ns
  metric_name         = "Http5xx"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 3
  datapoints_to_alarm = 2
  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

# Hardware / hypervisor failure: EC2 auto-recovery moves the instance to new
# hardware keeping its ID, EIP and EBS volume.
resource "aws_cloudwatch_metric_alarm" "system_status" {
  alarm_name          = "${local.name}-system-status-recover"
  alarm_description   = "EC2 system status check failed - auto-recover instance."
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = local.instance_dims
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  alarm_actions       = concat(local.alarm_actions, ["arn:${local.partition}:automate:${var.region}:ec2:recover"])
}

# Guest OS hung: reboot. Docker's restart policy brings the app back.
resource "aws_cloudwatch_metric_alarm" "instance_status" {
  alarm_name          = "${local.name}-instance-status-reboot"
  alarm_description   = "EC2 instance status check failed - reboot instance."
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_Instance"
  dimensions          = local.instance_dims
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  alarm_actions       = concat(local.alarm_actions, ["arn:${local.partition}:automate:${var.region}:ec2:reboot"])
}

resource "aws_cloudwatch_metric_alarm" "cpu_high" {
  alarm_name          = "${local.name}-cpu-high"
  namespace           = "AWS/EC2"
  metric_name         = "CPUUtilization"
  dimensions          = local.instance_dims
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 2
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  alarm_actions       = local.alarm_actions
}

# ============================================================ dashboard
resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = local.name
  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric", x = 0, y = 0, width = 12, height = 6
        properties = {
          title  = "Health check failures & restarts"
          region = var.region
          stat   = "Sum"
          period = 60
          metrics = [
            [local.metric_ns, "HealthCheckFailed", "InstanceId", aws_instance.app.id],
            [local.metric_ns, "ContainerRestart", "InstanceId", aws_instance.app.id],
            [local.metric_ns, "Rollback", "InstanceId", aws_instance.app.id],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 0, width = 12, height = 6
        properties = {
          title  = "Recovery & deploy duration (s)"
          region = var.region
          stat   = "Maximum"
          period = 60
          metrics = [
            [local.metric_ns, "RecoveryTimeSeconds", "InstanceId", aws_instance.app.id],
            [local.metric_ns, "DeployDurationSeconds", "InstanceId", aws_instance.app.id],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 6, width = 12, height = 6
        properties = {
          title   = "HTTP 5xx"
          region  = var.region
          stat    = "Sum"
          period  = 60
          metrics = [[local.metric_ns, "Http5xx"]]
        }
      },
      {
        type = "metric", x = 12, y = 6, width = 12, height = 6
        properties = {
          title  = "Host CPU / memory / disk"
          region = var.region
          stat   = "Average"
          period = 300
          metrics = [
            ["AWS/EC2", "CPUUtilization", "InstanceId", aws_instance.app.id],
            ["${local.metric_ns}/Host", "mem_used_percent", "InstanceId", aws_instance.app.id],
            ["${local.metric_ns}/Host", "disk_used_percent", "InstanceId", aws_instance.app.id, "path", "/", "device", "nvme0n1p1", "fstype", "xfs"],
          ]
        }
      },
      {
        type = "log", x = 0, y = 12, width = 24, height = 6
        properties = {
          title  = "Recent deploy / watchdog events"
          region = var.region
          query  = "SOURCE '${aws_cloudwatch_log_group.host.name}' | fields @timestamp, @logStream, @message | sort @timestamp desc | limit 50"
          view   = "table"
        }
      },
    ]
  })
}
