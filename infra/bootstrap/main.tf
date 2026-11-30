# One-time bootstrap: the S3 bucket that holds remote Terraform state for infra/envs/prod.
# This stack itself uses local state (it only owns one bucket).
#
#   cd infra/bootstrap && terraform init && terraform apply
#   → copy the `state_bucket` output into infra/envs/prod/backend.tf

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.74"
    }
  }
}

provider "aws" {
  region = "us-east-1"
  default_tags {
    tags = {
      Project   = "formcoach"
      ManagedBy = "terraform"
      Stack     = "bootstrap"
    }
  }
}

data "aws_caller_identity" "current" {}

module "state_bucket" {
  source  = "terraform-aws-modules/s3-bucket/aws"
  version = "~> 5.18"

  # Account ID suffix keeps the globally-unique name stable and collision-free.
  bucket = "formcoach-tfstate-${data.aws_caller_identity.current.account_id}"

  versioning = { enabled = true } # recover from a bad apply / corrupted state

  server_side_encryption_configuration = {
    rule = {
      apply_server_side_encryption_by_default = { sse_algorithm = "AES256" }
    }
  }

  # Private, owner-enforced, TLS-only.
  block_public_acls                     = true
  block_public_policy                   = true
  ignore_public_acls                    = true
  restrict_public_buckets               = true
  control_object_ownership              = true
  object_ownership                      = "BucketOwnerEnforced"
  attach_deny_insecure_transport_policy = true

  force_destroy = false
}

output "state_bucket" {
  value = module.state_bucket.s3_bucket_id
}
