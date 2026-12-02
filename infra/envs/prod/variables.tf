variable "region" {
  type    = string
  default = "us-east-1"
}

variable "domain" {
  description = "Apex domain managed (manually) in Cloudflare."
  type        = string
  default     = "tlecuyer.codes"
}

variable "demo_mode" {
  description = "When true: provisioned concurrency on the AI containers. Turn on only for rehearsal/presentation (cost)."
  type        = bool
  default     = false
}

# ---- Secrets: set in terraform.tfvars (gitignored). Never commit. ----
variable "gemini_api_key" {
  type      = string
  sensitive = true
  default   = ""
}

variable "groq_api_key" {
  type      = string
  sensitive = true
  default   = ""
}

variable "google_oauth_client_id" {
  type    = string
  default = ""
}

variable "google_oauth_client_secret" {
  type      = string
  sensitive = true
  default   = ""
}

variable "turnstile_site_key" {
  type    = string
  default = ""
}

variable "turnstile_secret_key" {
  type      = string
  sensitive = true
  default   = ""
}

variable "alarm_email" {
  description = "Email that receives CloudWatch alarm notifications via SNS."
  type        = string
  default     = ""
}

variable "paused" {
  description = "Cost pause between work sessions: removes RDS Proxy, the VPC interface endpoints and the warmer (the ~$2/day idle items). Stop RDS separately (scripts/pause.sh). Data, Cognito, DNS and everything else stay."
  type        = bool
  default     = false
}
