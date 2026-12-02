# ---------------------------------------------------------------------------
# API tier: API Gateway REST API (v1) defined by an OpenAPI 3 document built in HCL.
#   - every path/method is its own API Gateway resource with a Lambda proxy integration
#   - Cognito User Pool authorizer on everything except /health and CORS preflights
#   - request body validation, stage throttling, JSON access logs, X-Ray
#   - custom domain api.<domain> (Regional, ACM) behind Cloudflare; once DNS is live,
#     `lock_api_to_cloudflare = true` disables execute-api and allows Cloudflare IPs only
# No community module exists for REST (v1) APIs (apigateway-v2 = HTTP/WebSocket), so these
# are raw resources.
# ---------------------------------------------------------------------------

variable "lock_api_to_cloudflare" {
  description = "Disable the default execute-api endpoint and only allow Cloudflare IP ranges."
  type        = bool
  default     = false
}

variable "api_domain_enabled" {
  description = "Create the api.<domain> custom domain (requires the ACM cert to be ISSUED → add its CNAME in Cloudflare first)."
  type        = bool
  default     = false
}

data "http" "cloudflare_ipv4" {
  url = "https://www.cloudflare.com/ips-v4"
}

data "http" "cloudflare_ipv6" {
  url = "https://www.cloudflare.com/ips-v6"
}

locals {
  cloudflare_ipv4_cidrs = split("\n", trimspace(data.http.cloudflare_ipv4.response_body))
  cloudflare_cidrs = concat(
    local.cloudflare_ipv4_cidrs,
    split("\n", trimspace(data.http.cloudflare_ipv6.response_body)),
  )

  api_lambda_uri = "arn:aws:apigateway:${var.region}:lambda:path/2015-03-31/functions/${module.lambda_api.lambda_function_arn}/invocations"

  # path → { method → { auth, validate_body_model } }
  api_routes = {
    "/health"                           = { get = { auth = false } }
    "/me"                               = { get = {}, put = { model = "MeUpdate" } }
    "/exercises"                        = { get = {} }
    "/programs/templates"               = { get = {} }
    "/programs"                         = { post = { model = "ProgramStart" } }
    "/programs/current"                 = { get = {} }
    "/workouts"                         = { get = {}, post = {} }
    "/workouts/{workoutId}"             = { get = {} }
    "/workouts/{workoutId}/sets"        = { post = { model = "SetCreate" } }
    "/workouts/{workoutId}/complete"    = { post = {} }
    "/workouts/{workoutId}/explanation" = { post = {} }
    "/workouts/{workoutId}/adjustment"  = { get = {} }
    "/form-analyses"                    = { post = {} }
    "/form-analyses/{analysisId}"       = { get = {} }
    "/form-analyses/{analysisId}/cues"  = { post = {} }
    "/voice-logs"                       = { post = {} }
    "/status"                           = { get = {} }
    "/admin/chaos"                      = { get = {}, put = {} }
    "/sets/{setId}"                     = { patch = { model = "SetUpdate" }, delete = {} }
    "/progress/{exercise}"              = { get = {} }
  }

  proxy_integration = {
    type                = "aws_proxy"
    httpMethod          = "POST"
    uri                 = local.api_lambda_uri
    passthroughBehavior = "when_no_match"
    timeoutInMillis     = 29000
  }

  path_params = {
    for p in keys(local.api_routes) : p => [
      for name in regexall("\\{([^}]+)\\}", p) : { name = name[0], in = "path", required = true, schema = { type = "string" } }
    ]
  }

  openapi = {
    openapi = "3.0.1"
    info    = { title = "${local.name}-api", version = "1.0.0", description = "FormCoach REST API" }

    paths = {
      for path, methods in local.api_routes : path => merge(
        {
          for m, cfg in methods : m => merge(
            {
              operationId                       = "${m}${replace(title(replace(replace(path, "/", " "), "{", "by ")), "/[^A-Za-z]/", "")}"
              parameters                        = local.path_params[path]
              responses                         = { "200" = { description = "OK" } }
              "x-amazon-apigateway-integration" = local.proxy_integration
            },
            merge([for a in [try(cfg.auth, true)] : { security = [{ cognito = [] }] } if a]...),
            merge([for model in compact([try(cfg.model, "")]) : {
              requestBody                             = { required = true, content = { "application/json" = { schema = { "$ref" = "#/components/schemas/${model}" } } } }
              "x-amazon-apigateway-request-validator" = "body"
            }]...),
          )
        },
        {
          # CORS preflight: unauthenticated, answered by the Lambda's CORS config.
          options = {
            parameters                        = local.path_params[path]
            responses                         = { "204" = { description = "CORS preflight" } }
            "x-amazon-apigateway-integration" = local.proxy_integration
          }
        },
      )
    }

    components = {
      securitySchemes = {
        cognito = {
          type                             = "apiKey"
          name                             = "Authorization"
          in                               = "header"
          "x-amazon-apigateway-authtype"   = "cognito_user_pools"
          "x-amazon-apigateway-authorizer" = { type = "cognito_user_pools", providerARNs = [module.cognito.arn] }
        }
      }
      schemas = {
        MeUpdate = {
          type = "object", additionalProperties = false
          properties = {
            display_name = { type = "string", maxLength = 80 }
            unit_pref    = { type = "string", enum = ["lb", "kg"] }
          }
        }
        ProgramStart = {
          type = "object", required = ["template", "starting_loads_lb"]
          properties = {
            template          = { type = "string", maxLength = 64 }
            starting_loads_lb = { type = "object", additionalProperties = { type = "number", minimum = 0, maximum = 2000 } }
          }
        }
        SetCreate = {
          type = "object", required = ["exercise", "load_lb", "reps"], additionalProperties = false
          properties = {
            exercise = { type = "string", maxLength = 32 }
            load_lb  = { type = "number", minimum = 0, maximum = 2000 }
            reps     = { type = "integer", minimum = 0, maximum = 100 }
            rpe      = { type = "number", minimum = 1, maximum = 10 }
            source   = { type = "string", enum = ["manual", "voice", "form"] }
          }
        }
        SetUpdate = {
          type = "object", additionalProperties = false
          properties = {
            load_lb = { type = "number", minimum = 0, maximum = 2000 }
            reps    = { type = "integer", minimum = 0, maximum = 100 }
            rpe     = { type = "number", minimum = 1, maximum = 10 }
          }
        }
      }
    }

    "x-amazon-apigateway-request-validators" = {
      body = { validateRequestBody = true, validateRequestParameters = false }
    }

    # Gateway-generated errors (401 from the authorizer, 400 from validation, 429 throttling)
    # need CORS headers too, or the browser hides them behind a CORS error.
    "x-amazon-apigateway-gateway-responses" = {
      for t in ["DEFAULT_4XX", "DEFAULT_5XX"] : t => {
        responseParameters = {
          "gatewayresponse.header.Access-Control-Allow-Origin"  = "'https://${local.app_host}'"
          "gatewayresponse.header.Access-Control-Allow-Headers" = "'Authorization,Content-Type,Idempotency-Key,X-Request-Id'"
          "gatewayresponse.header.Vary"                         = "'Origin'"
        }
      }
    }
  }

  api_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [merge(
      { Effect = "Allow", Principal = "*", Action = "execute-api:Invoke", Resource = "${aws_api_gateway_rest_api.this.execution_arn}/*" },
      var.lock_api_to_cloudflare ? { Condition = { IpAddress = { "aws:SourceIp" = local.cloudflare_cidrs } } } : {},
    )]
  })
}

resource "aws_api_gateway_rest_api" "this" {
  name                         = "${local.name}-api"
  description                  = "FormCoach REST API (Lambda proxy, Cognito authorizer)"
  body                         = jsonencode(local.openapi)
  disable_execute_api_endpoint = var.lock_api_to_cloudflare
  put_rest_api_mode            = "overwrite"

  endpoint_configuration {
    types = ["REGIONAL"]
  }
}

# Separate resource so the policy can use the API's full ARN (AWS normalises the short
# "execute-api:/*" form to the full ARN, which caused a perpetual diff when inline).
resource "aws_api_gateway_rest_api_policy" "this" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  policy      = local.api_policy
}

resource "aws_api_gateway_deployment" "this" {
  rest_api_id = aws_api_gateway_rest_api.this.id

  triggers = {
    redeploy = sha1(join("|", [jsonencode(local.openapi), local.api_policy, tostring(var.lock_api_to_cloudflare)]))
  }

  lifecycle {
    create_before_destroy = true
  }

  depends_on = [aws_api_gateway_rest_api_policy.this]
}

# Account-level setting so API Gateway can write logs (LabRole trusts apigateway.amazonaws.com).
resource "aws_api_gateway_account" "this" {
  cloudwatch_role_arn = local.lab_role_arn
}

module "api_access_logs" {
  source  = "terraform-aws-modules/cloudwatch/aws//modules/log-group"
  version = "~> 6.0"

  name              = "/aws/apigateway/${local.name}-api/access"
  retention_in_days = 14
}

resource "aws_api_gateway_stage" "prod" {
  rest_api_id          = aws_api_gateway_rest_api.this.id
  deployment_id        = aws_api_gateway_deployment.this.id
  stage_name           = "prod"
  xray_tracing_enabled = true

  access_log_settings {
    destination_arn = module.api_access_logs.cloudwatch_log_group_arn
    format = jsonencode({
      requestId   = "$context.requestId"
      ip          = "$context.identity.sourceIp"
      method      = "$context.httpMethod"
      resource    = "$context.resourcePath"
      path        = "$context.path"
      status      = "$context.status"
      latencyMs   = "$context.responseLatency"
      integMs     = "$context.integration.latency"
      user        = "$context.authorizer.claims.sub"
      error       = "$context.error.message"
      validation  = "$context.error.validationErrorString"
      userAgent   = "$context.identity.userAgent"
      requestTime = "$context.requestTime"
    })
  }

  depends_on = [aws_api_gateway_account.this]
}

resource "aws_api_gateway_method_settings" "all" {
  rest_api_id = aws_api_gateway_rest_api.this.id
  stage_name  = aws_api_gateway_stage.prod.stage_name
  method_path = "*/*"

  settings {
    metrics_enabled        = true
    logging_level          = "ERROR"
    data_trace_enabled     = false
    throttling_rate_limit  = 20
    throttling_burst_limit = 40
  }
}

# --- Custom domain: api.<domain> (Regional endpoint + ACM cert, validated via a Cloudflare CNAME) ---

module "acm_api" {
  source  = "terraform-aws-modules/acm/aws"
  version = "~> 6.3"

  domain_name            = local.api_host
  validation_method      = "DNS"
  create_route53_records = false # DNS lives in Cloudflare: the CNAME is added by hand (docs/cloudflare-setup.md)
  wait_for_validation    = false
}

resource "aws_api_gateway_domain_name" "api" {
  count                    = var.api_domain_enabled ? 1 : 0
  domain_name              = local.api_host
  regional_certificate_arn = module.acm_api.acm_certificate_arn
  security_policy          = "TLS_1_2"

  endpoint_configuration {
    types = ["REGIONAL"]
  }
}

resource "aws_api_gateway_base_path_mapping" "v1" {
  count       = var.api_domain_enabled ? 1 : 0
  api_id      = aws_api_gateway_rest_api.this.id
  stage_name  = aws_api_gateway_stage.prod.stage_name
  domain_name = aws_api_gateway_domain_name.api[0].domain_name
  base_path   = "v1"
}

output "api" {
  value = {
    invoke_url        = aws_api_gateway_stage.prod.invoke_url
    custom_url        = "https://${local.api_host}/v1"
    acm_status        = module.acm_api.acm_certificate_status
    acm_validation    = [for o in module.acm_api.acm_certificate_domain_validation_options : { type = o.resource_record_type, name = o.resource_record_name, value = o.resource_record_value }]
    cloudflare_target = var.api_domain_enabled ? aws_api_gateway_domain_name.api[0].regional_domain_name : "(set api_domain_enabled = true once the cert is ISSUED)"
  }
}
