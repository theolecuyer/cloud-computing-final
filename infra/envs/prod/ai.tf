# ---------------------------------------------------------------------------
# AI tier: Lambdas OUTSIDE the VPC (they need internet egress for LLM/Groq APIs and
# have no DB access). Self-hosted models run as arm64 container images from ECR.
# ---------------------------------------------------------------------------

locals {
  ai_images = toset(["stt", "form-model"])
}

module "ecr" {
  source   = "terraform-aws-modules/ecr/aws"
  version  = "~> 3.2"
  for_each = local.ai_images

  repository_name                 = "${local.name}-${each.key}"
  repository_image_tag_mutability = "IMMUTABLE" # every deploy is a new, traceable tag
  repository_image_scan_on_push   = true
  repository_force_delete         = true
  create_repository_policy        = false # same-account Lambda pulls via LabRole
  attach_repository_policy        = false

  repository_lifecycle_policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the 5 most recent images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 5 }
      action       = { type = "expire" }
    }]
  })
}

variable "stt_image_tag" {
  description = "Tag of the STT image in ECR (pushed by scripts/push_image.sh). Empty = don't create the function yet."
  type        = string
  default     = ""
}

module "lambda_stt" {
  source  = "terraform-aws-modules/lambda/aws"
  version = "~> 8.13"
  create  = var.stt_image_tag != ""

  function_name = "${local.name}-stt"
  description   = "Self-hosted speech-to-text (faster-whisper tiny.en int8, CTranslate2)"
  package_type  = "Image"
  image_uri     = "${module.ecr["stt"].repository_url}:${var.stt_image_tag}"
  architectures = ["arm64"]
  memory_size   = 6144 # benchmarked: 3 GB→680 ms, 6 GB→420 ms, 10 GB→413 ms warm (docs/runbook.md)
  timeout       = 30

  create_package = false
  create_role    = false
  lambda_role    = local.lab_role_arn

  environment_variables = {
    STT_ENGINE = "whisper-tiny"
  }

  tracing_mode                      = "Active"
  logging_log_format                = "JSON"
  cloudwatch_logs_retention_in_days = 14
}

# --- LLM API keys: SSM Parameter Store SecureString (KMS-encrypted), read by the gateway at cold start ---
locals {
  llm_key_values = { gemini = var.gemini_api_key, groq = var.groq_api_key }
  # Only the boolean "is a key configured?" is declassified, never the key itself.
  llm_key_names = toset([for k in ["gemini", "groq"] : k if nonsensitive(local.llm_key_values[k] != "")])
}

module "ssm_llm_keys" {
  source   = "terraform-aws-modules/ssm-parameter/aws"
  version  = "~> 2.1"
  for_each = local.llm_key_names

  name        = "/${local.name}/llm/${each.key}-api-key"
  description = "${each.key} API key for the LLM gateway"
  value       = local.llm_key_values[each.key]
  secure_type = true
}

variable "groq_model" {
  description = "Groq model id for the fallback provider."
  type        = string
  default     = "llama-3.3-70b-versatile"
}

module "lambda_llm_gateway" {
  source  = "terraform-aws-modules/lambda/aws"
  version = "~> 8.13"

  function_name = "${local.name}-llm-gateway"
  description   = "External LLM gateway: Gemini -> Groq failover, circuit breaker, grounded prompts"
  handler       = "handler.handler"
  runtime       = "python3.12"
  architectures = ["arm64"]
  timeout       = 12
  memory_size   = 256

  create_role = false
  lambda_role = local.lab_role_arn

  source_path   = "${local.services_dir}/ai/llm_gateway"
  artifacts_dir = "${path.root}/builds"

  environment_variables = {
    LLM_PROVIDERS    = "gemini,groq"
    GEMINI_MODEL     = "gemini-3.5-flash-lite"
    GROQ_MODEL       = var.groq_model
    LLM_TIMEOUT_S    = "4"
    GEMINI_KEY_PARAM = "/${local.name}/llm/gemini-api-key"
    GROQ_KEY_PARAM   = "/${local.name}/llm/groq-api-key"
    STT_FUNCTION     = "${local.name}-stt"
    STT_HEDGE_S      = "1.5"
  }

  tracing_mode                      = "Active"
  logging_log_format                = "JSON"
  cloudwatch_logs_retention_in_days = 14
}

variable "form_model_image_tag" {
  description = "Tag of the form-model image in ECR (scripts/push_image.sh form_model formcoach-form-model)."
  type        = string
  default     = ""
}

module "lambda_form_model" {
  source  = "terraform-aws-modules/lambda/aws"
  version = "~> 8.13"
  create  = var.form_model_image_tag != ""

  function_name = "${local.name}-form-model"
  description   = "Self-hosted form analysis: Exercise-Correction (HF, MIT) models as ONNX + geometry rules"
  package_type  = "Image"
  image_uri     = "${module.ecr["form-model"].repository_url}:${var.form_model_image_tag}"
  architectures = ["x86_64"] # ONNX Runtime aborts on Lambda arm64 (see Dockerfile)
  memory_size   = 1024
  timeout       = 20

  create_package = false
  create_role    = false
  lambda_role    = local.lab_role_arn

  tracing_mode                      = "Active"
  logging_log_format                = "JSON"
  cloudwatch_logs_retention_in_days = 14
}
