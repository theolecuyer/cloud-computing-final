# ---------------------------------------------------------------------------
# Static frontend: S3 website bucket named exactly app.<domain> (S3 website endpoints route
# by Host header, and Cloudflare forwards Host = app.<domain>).
#
# Bucket shell is created with the AWS CLI because the Learner Lab SCP denies
# s3:GetBucketObjectLockConfiguration, which aws_s3_bucket (and the s3-bucket module) read on
# every refresh. Everything ABOUT the bucket is managed below as aws_s3_bucket_* resources.
#
# Access: GetObject only from Cloudflare IP ranges → the site is unreachable except through
# Cloudflare's CDN/WAF; the raw S3 website URL returns 403.
# ---------------------------------------------------------------------------

locals {
  app_bucket = local.app_host
}

resource "terraform_data" "app_bucket" {
  input = local.app_bucket

  provisioner "local-exec" {
    command = "aws s3api head-bucket --bucket ${self.input} 2>/dev/null || aws s3api create-bucket --bucket ${self.input} --region ${var.region}"
  }

  provisioner "local-exec" {
    when    = destroy
    command = "aws s3 rb s3://${self.input} --force"
  }
}

resource "aws_s3_bucket_ownership_controls" "app" {
  bucket = terraform_data.app_bucket.output
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "app" {
  bucket = terraform_data.app_bucket.output
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "app" {
  bucket = terraform_data.app_bucket.output
  versioning_configuration {
    status = "Enabled" # instant rollback of a bad deploy
  }
}

# An IP-restricted policy is not "public" in S3's evaluation, so all four blocks stay on.
resource "aws_s3_bucket_public_access_block" "app" {
  bucket                  = terraform_data.app_bucket.output
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_website_configuration" "app" {
  bucket = terraform_data.app_bucket.output

  index_document {
    suffix = "index.html"
  }
  # SPA: unknown paths (deep links like /workouts/123) fall back to the app shell.
  error_document {
    key = "index.html"
  }
}

resource "aws_s3_bucket_policy" "app" {
  bucket = terraform_data.app_bucket.output
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "CloudflareOnlyRead"
        Effect    = "Allow"
        Principal = "*"
        Action    = "s3:GetObject"
        Resource  = "arn:aws:s3:::${local.app_bucket}/*"
        # S3 website endpoints are IPv4-only, so Cloudflare always connects over IPv4. (Including
        # Cloudflare's IPv6 /29 also made S3 classify the policy as public and BPA rejected it.)
        Condition = { IpAddress = { "aws:SourceIp" = local.cloudflare_ipv4_cidrs } }
      },
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.app, aws_s3_bucket_ownership_controls.app]
}

output "frontend" {
  value = {
    bucket            = local.app_bucket
    website_endpoint  = aws_s3_bucket_website_configuration.app.website_endpoint
    cloudflare_target = aws_s3_bucket_website_configuration.app.website_endpoint
  }
}
