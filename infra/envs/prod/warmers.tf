# ---------------------------------------------------------------------------
# Keep-warm schedule: one EventBridge rule (every 5 min) pings each latency-sensitive Lambda so
# demo requests don't pay cold starts (STT ~1–9 s, VPC API ~0.8 s). Cost: ~35k tiny invocations
# a month (free tier). Provisioned concurrency is the production alternative (paid, see cost.md).
# ---------------------------------------------------------------------------

locals {
  api_health_event = {
    resource          = "/health", path = "/health", httpMethod = "GET", headers = { "x-warmer" = "1" },
    multiValueHeaders = {}, queryStringParameters = null, pathParameters = null, body = null, isBase64Encoded = false,
    requestContext    = { requestId = "warmer", stage = "prod", httpMethod = "GET", resourcePath = "/health" }
  }
  warm_targets = var.paused ? {} : {
    api        = { arn = module.lambda_api.lambda_function_arn, input = local.api_health_event }
    gateway    = { arn = module.lambda_llm_gateway.lambda_function_arn, input = { warmup = true } }
    stt        = { arn = module.lambda_stt.lambda_function_arn, input = { warmup = true } }
    form_model = { arn = module.lambda_form_model.lambda_function_arn, input = { warmup = true } }
  }
}

module "warmer" {
  source  = "terraform-aws-modules/eventbridge/aws"
  version = "~> 4.4"
  create  = !var.paused

  create_bus  = false
  create_role = false # Lambda targets are authorised by resource policies (below), not a role

  rules = {
    "${local.name}-warmer" = {
      description         = "Keep latency-sensitive Lambdas warm"
      schedule_expression = "rate(5 minutes)"
    }
  }
  targets = {
    "${local.name}-warmer" = [for k, t in local.warm_targets : { name = "warm-${k}", arn = t.arn, input = jsonencode(t.input) }]
  }
}

resource "aws_lambda_permission" "warmer" {
  for_each      = local.warm_targets
  statement_id  = "AllowWarmerInvoke"
  action        = "lambda:InvokeFunction"
  function_name = each.value.arn
  principal     = "events.amazonaws.com"
  source_arn    = try(module.warmer.eventbridge_rule_arns["${local.name}-warmer"], null)
}
