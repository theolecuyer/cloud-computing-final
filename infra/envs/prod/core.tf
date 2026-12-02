# ---------------------------------------------------------------------------
# Core (in-VPC) Lambdas. Shared settings live in locals; each function is a lambda module.
# ---------------------------------------------------------------------------

locals {
  services_dir = "${path.root}/../../../services"

  core_env = {
    DB_PROXY_HOST = var.paused ? "paused.invalid" : module.rds_proxy.proxy_endpoint
    DB_PORT       = "5432"
    DB_USER       = local.db_username
    DB_NAME       = local.db_name
    DB_SECRET_ARN = module.rds.db_instance_master_user_secret_arn

    LLM_GATEWAY_FUNCTION = "${local.name}-llm-gateway"
    FORM_MODEL_FUNCTION  = "${local.name}-form-model"
    STT_FUNCTION         = "${local.name}-stt"
  }
}

module "lambda_migrate" {
  source  = "terraform-aws-modules/lambda/aws"
  version = "~> 8.13"

  function_name = "${local.name}-migrate"
  description   = "Applies SQL migrations to RDS via RDS Proxy"
  handler       = "handler.handler"
  runtime       = "python3.12"
  architectures = ["arm64"]
  timeout       = 120
  memory_size   = 256

  create_role = false
  lambda_role = local.lab_role_arn

  source_path = [
    { path = "${local.services_dir}/core/migrate", pip_requirements = true },
    { path = "${local.services_dir}/core/shared", prefix_in_zip = "shared" },
    { path = "${path.root}/../../../db/migrations", prefix_in_zip = "migrations" },
  ]
  artifacts_dir = "${path.root}/builds"

  vpc_subnet_ids         = module.vpc.private_subnets
  vpc_security_group_ids = [module.sg_lambda_core.id]

  environment_variables = local.core_env

  tracing_mode                      = "Active"
  logging_log_format                = "JSON"
  cloudwatch_logs_retention_in_days = 14
}

# Run migrations whenever any migration file changes.
resource "aws_lambda_invocation" "migrate" {
  function_name = module.lambda_migrate.lambda_function_name
  input = jsonencode({
    action = "migrate"
    hash   = sha1(join("", [for f in fileset("${path.root}/../../../db/migrations", "*.sql") : filesha1("${path.root}/../../../db/migrations/${f}")]))
  })

  depends_on = [module.rds_proxy, module.vpc_endpoints]
}

output "migrate_result" {
  value = jsondecode(aws_lambda_invocation.migrate.result)
}

module "lambda_api" {
  source  = "terraform-aws-modules/lambda/aws"
  version = "~> 8.13"

  function_name = "${local.name}-api"
  description   = "REST API: profile, programs, workouts, sets, progress (RDS via Proxy)"
  handler       = "handler.handler"
  runtime       = "python3.12"
  architectures = ["arm64"]
  timeout       = 25 # voice: STT (≤9 s) + optional LLM parse
  memory_size   = 512

  create_role = false
  lambda_role = local.lab_role_arn

  source_path = [
    { path = "${local.services_dir}/core/api", pip_requirements = true },
    { path = "${local.services_dir}/core/shared", prefix_in_zip = "shared" },
  ]
  artifacts_dir = "${path.root}/builds"

  vpc_subnet_ids         = module.vpc.private_subnets
  vpc_security_group_ids = [module.sg_lambda_core.id]

  environment_variables = merge(local.core_env, {
    CORS_ORIGIN                  = "https://${local.app_host}"
    CORS_EXTRA_ORIGINS           = "http://localhost:5173"
    POWERTOOLS_SERVICE_NAME      = "api"
    POWERTOOLS_METRICS_NAMESPACE = "FormCoach"
    POWERTOOLS_LOG_LEVEL         = "INFO"
  })

  allowed_triggers = {
    apigw = {
      service    = "apigateway"
      source_arn = "${aws_api_gateway_rest_api.this.execution_arn}/*/*"
    }
  }
  create_current_version_allowed_triggers = false

  tracing_mode                      = "Active"
  logging_log_format                = "JSON"
  cloudwatch_logs_retention_in_days = 14
}
