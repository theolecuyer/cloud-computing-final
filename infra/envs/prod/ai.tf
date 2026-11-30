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
