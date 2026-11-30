# FormCoach production stack. Modules are added phase by phase (see PLAN.md §6–§7).

data "aws_caller_identity" "current" {}

# Learner Lab: IAM creation is blocked — every service uses the pre-made LabRole.
data "aws_iam_role" "lab" {
  name = "LabRole"
}

locals {
  name         = "formcoach"
  app_host     = "app.${var.domain}"
  api_host     = "api.${var.domain}"
  lab_role_arn = data.aws_iam_role.lab.arn
}
