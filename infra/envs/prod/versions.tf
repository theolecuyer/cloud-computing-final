terraform {
  required_version = ">= 1.10" # S3 native locking (use_lockfile)

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.74"
    }
    http = {
      source  = "hashicorp/http"
      version = "~> 3.5"
    }
  }

  # Bucket comes from scripts/bootstrap_state.sh (CLI, not Terraform: Learner Lab SCP
  # denies s3:GetBucketObjectLockConfiguration, which aws_s3_bucket reads). Init with:
  #   terraform init -backend-config=backend.hcl
  backend "s3" {
    key          = "prod/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "formcoach"
      ManagedBy = "terraform"
      Env       = "prod"
    }
  }
}
