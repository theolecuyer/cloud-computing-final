# ---------------------------------------------------------------------------
# Observability: one CloudWatch dashboard for every tier + alarms → SNS email.
# Custom metrics come from the API (Powertools EMF, namespace FormCoach, service=api) and the
# LLM gateway (EMF, namespace FormCoach, dimension Provider / Task).
# ---------------------------------------------------------------------------

locals {
  region     = var.region
  api_name   = aws_api_gateway_rest_api.this.name
  functions  = ["${local.name}-api", "${local.name}-llm-gateway", "${local.name}-stt", "${local.name}-form-model", "${local.name}-cognito-turnstile"]
  short_name = { for f in local.functions : f => replace(f, "${local.name}-", "") }

  api_dims = ["ApiName", local.api_name, "Stage", "prod"]
}

locals {
  dashboard_widgets = [
    {
      type       = "text", x = 0, y = 0, width = 24, height = 2,
      properties = { markdown = "## FormCoach · production\nEdge: Cloudflare (DNS/CDN/WAF/Turnstile) → S3 SPA · API Gateway REST → Lambda (VPC) → RDS Proxy → PostgreSQL · AI: self-hosted Whisper + HF form models (Lambda containers), Gemini → Groq gateway" }
    },

    # --- API Gateway
    {
      type = "metric", x = 0, y = 2, width = 8, height = 6,
      properties = {
        title = "API requests & errors", region = local.region, view = "timeSeries", stacked = false, period = 60, stat = "Sum",
        metrics = [
          concat(["AWS/ApiGateway", "Count"], local.api_dims, [{ label = "Requests" }]),
          concat(["AWS/ApiGateway", "4XXError"], local.api_dims, [{ label = "4xx", color = "#ff9900" }]),
          concat(["AWS/ApiGateway", "5XXError"], local.api_dims, [{ label = "5xx", color = "#d13212" }]),
        ]
      }
    },
    {
      type = "metric", x = 8, y = 2, width = 8, height = 6,
      properties = {
        title = "API latency (ms)", region = local.region, view = "timeSeries", period = 60,
        metrics = [
          concat(["AWS/ApiGateway", "Latency"], local.api_dims, [{ stat = "p50", label = "p50" }]),
          concat(["AWS/ApiGateway", "Latency"], local.api_dims, [{ stat = "p95", label = "p95" }]),
          concat(["AWS/ApiGateway", "Latency"], local.api_dims, [{ stat = "p99", label = "p99" }]),
          concat(["AWS/ApiGateway", "IntegrationLatency"], local.api_dims, [{ stat = "p95", label = "integration p95" }]),
        ]
      }
    },
    {
      type = "metric", x = 16, y = 2, width = 8, height = 6,
      properties = {
        title = "Product activity", region = local.region, view = "timeSeries", period = 300, stat = "Sum",
        metrics = [
          ["FormCoach", "SetLogged", "service", "api", { label = "Sets logged" }],
          ["FormCoach", "WorkoutCompleted", "service", "api", { label = "Workouts completed" }],
          ["FormCoach", "FormAnalysis", "service", "api", { label = "Form checks" }],
          ["FormCoach", "VoiceParse_rules", "service", "api", { label = "Voice: parsed by rules" }],
          ["FormCoach", "VoiceParse_llm", "service", "api", { label = "Voice: parsed by LLM" }],
        ]
      }
    },

    # --- Lambda
    {
      type = "metric", x = 0, y = 8, width = 8, height = 6,
      properties = {
        title   = "Lambda invocations", region = local.region, view = "timeSeries", period = 300, stat = "Sum",
        metrics = [for f in local.functions : ["AWS/Lambda", "Invocations", "FunctionName", f, { label = local.short_name[f] }]]
      }
    },
    {
      type = "metric", x = 8, y = 8, width = 8, height = 6,
      properties = {
        title = "Lambda errors & throttles", region = local.region, view = "timeSeries", period = 300, stat = "Sum",
        metrics = concat(
          [for f in local.functions : ["AWS/Lambda", "Errors", "FunctionName", f, { label = "${local.short_name[f]} errors" }]],
          [for f in local.functions : ["AWS/Lambda", "Throttles", "FunctionName", f, { label = "${local.short_name[f]} throttles" }]],
        )
      }
    },
    {
      type = "metric", x = 16, y = 8, width = 8, height = 6,
      properties = {
        title   = "Lambda duration p95 (ms)", region = local.region, view = "timeSeries", period = 300, stat = "p95",
        metrics = [for f in local.functions : ["AWS/Lambda", "Duration", "FunctionName", f, { label = local.short_name[f] }]]
      }
    },

    # --- AI
    {
      type = "metric", x = 0, y = 14, width = 8, height = 6,
      properties = {
        title = "LLM latency by provider (ms)", region = local.region, view = "timeSeries", period = 300, stat = "p50",
        metrics = [
          ["FormCoach", "LLMLatency", "Provider", "gemini", { label = "Gemini p50" }],
          ["FormCoach", "LLMLatency", "Provider", "groq", { label = "Groq p50" }],
          ["FormCoach", "LLMLatency", "Provider", "self-hosted", { label = "Self-hosted STT p50" }],
        ]
      }
    },
    {
      type = "metric", x = 8, y = 14, width = 8, height = 6,
      properties = {
        title = "LLM resilience: success / error / fallback", region = local.region, view = "timeSeries", period = 300, stat = "Sum",
        metrics = [
          ["FormCoach", "LLMSuccess", "Provider", "gemini", { label = "Gemini OK", color = "#2ca02c" }],
          ["FormCoach", "LLMError", "Provider", "gemini", { label = "Gemini errors", color = "#d13212" }],
          ["FormCoach", "LLMSuccess", "Provider", "groq", { label = "Groq OK" }],
          ["FormCoach", "LLMFallback", "Provider", "groq", { label = "Served by fallback (Groq)", color = "#ff9900" }],
          ["FormCoach", "ExplanationFallback", "service", "api", { label = "Rule-based fallback text" }],
          ["FormCoach", "ModelUnavailable", "service", "api", { label = "Form model unavailable" }],
        ]
      }
    },
    {
      type = "metric", x = 16, y = 14, width = 8, height = 6,
      properties = {
        title = "AI feature latency (ms)", region = local.region, view = "timeSeries", period = 300, stat = "p50",
        metrics = [
          ["FormCoach", "VoiceLatencyMs", "service", "api", { label = "Voice end-to-end p50" }],
          ["FormCoach", "FormInferenceMs", "service", "api", { label = "Form model inference p50" }],
          ["AWS/Lambda", "Duration", "FunctionName", "${local.name}-stt", { label = "STT Lambda p50" }],
        ]
      }
    },

    # --- Data tier
    {
      type = "metric", x = 0, y = 20, width = 8, height = 6,
      properties = {
        title = "RDS Proxy connection pooling", region = local.region, view = "timeSeries", period = 60, stat = "Maximum",
        metrics = [
          ["AWS/RDS", "ClientConnections", "ProxyName", "${local.name}-proxy", { label = "Client connections (Lambdas)" }],
          ["AWS/RDS", "DatabaseConnections", "ProxyName", "${local.name}-proxy", { label = "Database connections (to Postgres)" }],
        ]
      }
    },
    {
      type = "metric", x = 8, y = 20, width = 8, height = 6,
      properties = {
        title = "RDS PostgreSQL", region = local.region, view = "timeSeries", period = 300,
        metrics = [
          ["AWS/RDS", "CPUUtilization", "DBInstanceIdentifier", "${local.name}-db", { stat = "Average", label = "CPU %" }],
          ["AWS/RDS", "DatabaseConnections", "DBInstanceIdentifier", "${local.name}-db", { stat = "Maximum", label = "Connections", yAxis = "right" }],
        ]
      }
    },
    {
      type = "metric", x = 16, y = 20, width = 8, height = 6,
      properties = {
        title = "RDS memory & storage (MB)", region = local.region, view = "timeSeries", period = 300, stat = "Average",
        metrics = [
          ["AWS/RDS", "FreeableMemory", "DBInstanceIdentifier", "${local.name}-db", { label = "Freeable memory" }],
          ["AWS/RDS", "FreeStorageSpace", "DBInstanceIdentifier", "${local.name}-db", { label = "Free storage", yAxis = "right" }],
        ]
      }
    },

    # --- Logs Insights
    {
      type = "log", x = 0, y = 26, width = 12, height = 6,
      properties = {
        title = "Cold starts (init duration, ms)", region = local.region, view = "table",
        query = "SOURCE '/aws/lambda/${local.name}-api' | SOURCE '/aws/lambda/${local.name}-stt' | SOURCE '/aws/lambda/${local.name}-form-model' | SOURCE '/aws/lambda/${local.name}-llm-gateway' | filter type = 'platform.initReport' | stats count() as cold_starts, avg(record.metrics.durationMs) as avg_init_ms, max(record.metrics.durationMs) as max_init_ms by @log",
      }
    },
    {
      type = "log", x = 12, y = 26, width = 12, height = 6,
      properties = {
        title = "Recent errors & warnings", region = local.region, view = "table",
        query = "SOURCE '/aws/lambda/${local.name}-api' | SOURCE '/aws/lambda/${local.name}-llm-gateway' | SOURCE '/aws/lambda/${local.name}-cognito-turnstile' | filter level in ['ERROR', 'WARNING'] | fields @timestamp, @log, message, llm_attempt_failed, error, turnstile | sort @timestamp desc | limit 20",
      }
    },
  ]
}

resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = "${local.name}-prod"
  dashboard_body = jsonencode({ widgets = local.dashboard_widgets })
}

output "dashboard_url" {
  value = "https://${var.region}.console.aws.amazon.com/cloudwatch/home?region=${var.region}#dashboards/dashboard/${aws_cloudwatch_dashboard.main.dashboard_name}"
}

# --- Alarms → SNS (email subscription only when alarm_email is set; confirm the AWS email once) ---

module "alerts" {
  source  = "terraform-aws-modules/sns/aws"
  version = "~> 7.2"

  name = "${local.name}-alerts"
  subscriptions = var.alarm_email == "" ? {} : {
    email = { protocol = "email", endpoint = var.alarm_email }
  }
}

locals {
  alarms = merge(
    {
      api-5xx = {
        description = "API returned 5xx responses (server-side failures)"
        namespace   = "AWS/ApiGateway", metric = "5XXError", stat = "Sum", threshold = 3, periods = 1, period = 300
        dimensions  = { ApiName = local.api_name, Stage = "prod" }
      }
      api-latency-p95 = {
        description = "API p95 latency above 5 s for 10 minutes"
        namespace   = "AWS/ApiGateway", metric = "Latency", stat = "p95", threshold = 5000, periods = 2, period = 300
        dimensions  = { ApiName = local.api_name, Stage = "prod" }
      }
      gemini-errors = {
        description = "Gemini failing repeatedly (requests are falling back to Groq / rule-based text)"
        namespace   = "FormCoach", metric = "LLMError", stat = "Sum", threshold = 3, periods = 1, period = 300
        dimensions  = { Provider = "gemini" }
      }
      form-model-unavailable = {
        description = "Form model Lambda unreachable from the API"
        namespace   = "FormCoach", metric = "ModelUnavailable", stat = "Sum", threshold = 1, periods = 1, period = 300
        dimensions  = { service = "api" }
      }
      rds-cpu = {
        description = "RDS CPU above 80 % for 10 minutes"
        namespace   = "AWS/RDS", metric = "CPUUtilization", stat = "Average", threshold = 80, periods = 2, period = 300
        dimensions  = { DBInstanceIdentifier = "${local.name}-db" }
      }
    },
    { for f in local.functions : "lambda-errors-${local.short_name[f]}" => {
      description = "${f} raised errors"
      namespace   = "AWS/Lambda", metric = "Errors", stat = "Sum", threshold = 3, periods = 1, period = 300
      dimensions  = { FunctionName = f }
    } },
    { for f in local.functions : "lambda-throttles-${local.short_name[f]}" => {
      description = "${f} was throttled (concurrency limit)"
      namespace   = "AWS/Lambda", metric = "Throttles", stat = "Sum", threshold = 1, periods = 1, period = 300
      dimensions  = { FunctionName = f }
    } },
  )
}

module "alarms" {
  source   = "terraform-aws-modules/cloudwatch/aws//modules/metric-alarm"
  version  = "~> 6.0"
  for_each = local.alarms

  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = each.value.description
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = each.value.threshold
  evaluation_periods  = each.value.periods
  period              = each.value.period
  statistic           = contains(["Sum", "Average", "Maximum", "Minimum", "SampleCount"], each.value.stat) ? each.value.stat : null
  extended_statistic  = contains(["Sum", "Average", "Maximum", "Minimum", "SampleCount"], each.value.stat) ? null : each.value.stat
  treat_missing_data  = "notBreaching"

  alarm_actions = [module.alerts.topic_arn]
  ok_actions    = [module.alerts.topic_arn]
}
