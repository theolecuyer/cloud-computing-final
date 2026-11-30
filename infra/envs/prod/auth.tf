# ---------------------------------------------------------------------------
# Identity tier: Cognito User Pool with
#   - email/password (custom SPA forms, USER_PASSWORD_AUTH over TLS)
#   - Google as a federated OIDC/OAuth 2.0 IdP (Authorization Code + PKCE)
#   - server-side Cloudflare Turnstile check in Pre sign-up / Pre authentication triggers
# The `users` DB row is created lazily by the API on first authenticated request.
# ---------------------------------------------------------------------------

locals {
  cognito_domain_prefix = "formcoach-tlecuyer" # → https://formcoach-tlecuyer.auth.us-east-1.amazoncognito.com
  app_origins           = ["https://${local.app_host}", "http://localhost:5173"]
}

# --- Turnstile trigger (outside VPC: must reach challenges.cloudflare.com) ---
module "lambda_turnstile" {
  source  = "terraform-aws-modules/lambda/aws"
  version = "~> 8.13"

  function_name = "${local.name}-cognito-turnstile"
  description   = "Cognito Pre sign-up / Pre auth: verifies Cloudflare Turnstile token server-side"
  handler       = "handler.handler"
  runtime       = "python3.12"
  architectures = ["arm64"]
  timeout       = 5 # Cognito waits max 5 s for a trigger
  memory_size   = 256

  create_role = false
  lambda_role = local.lab_role_arn

  source_path   = "${local.services_dir}/cognito_triggers/turnstile"
  artifacts_dir = "${path.root}/builds"

  environment_variables = {
    TURNSTILE_SECRET_KEY = var.turnstile_secret_key
    TURNSTILE_HOSTNAMES  = "${local.app_host},localhost"
  }

  allowed_triggers = {
    cognito = {
      principal  = "cognito-idp.amazonaws.com"
      source_arn = module.cognito.arn
    }
  }
  create_current_version_allowed_triggers = false

  tracing_mode                      = "Active"
  logging_log_format                = "JSON"
  cloudwatch_logs_retention_in_days = 14
}

module "cognito" {
  source  = "lgallard/cognito-user-pool/aws"
  version = "~> 5.1"

  user_pool_name = local.name
  user_pool_tier = "ESSENTIALS"

  # Self-service sign-up (module default is admin-only).
  admin_create_user_config_allow_admin_create_user_only = false
  deletion_protection                                   = "ACTIVE"

  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  username_configuration   = { case_sensitive = false }

  password_policy = {
    minimum_length                   = 10
    require_lowercase                = true
    require_numbers                  = true
    require_symbols                  = false
    require_uppercase                = true
    temporary_password_validity_days = 7
    password_history_size            = 0
  }

  recovery_mechanisms = [{ name = "verified_email", priority = 1 }]

  # Cognito's built-in email sender (50/day) is enough for a class demo; SES is a production iteration.
  email_configuration = { email_sending_account = "COGNITO_DEFAULT" }

  verification_message_template = {
    default_email_option = "CONFIRM_WITH_CODE"
    email_subject        = "Your FormCoach verification code"
    email_message        = "Your FormCoach verification code is {####}"
  }

  lambda_config = {
    pre_sign_up        = module.lambda_turnstile.lambda_function_arn
    pre_authentication = module.lambda_turnstile.lambda_function_arn
  }

  string_schemas = [{
    name                         = "name"
    attribute_data_type          = "String"
    developer_only_attribute     = false
    mutable                      = true
    required                     = false
    string_attribute_constraints = { min_length = 0, max_length = 128 }
  }]

  domain                       = local.cognito_domain_prefix
  domain_managed_login_version = 1

  identity_providers = [{
    provider_name = "Google"
    provider_type = "Google"
    provider_details = {
      client_id        = var.google_oauth_client_id
      client_secret    = var.google_oauth_client_secret
      authorize_scopes = "openid email profile"
    }
    attribute_mapping = {
      email          = "email"
      email_verified = "email_verified"
      name           = "name"
      username       = "sub"
    }
  }]

  clients = [{
    name                                 = "${local.name}-spa"
    generate_secret                      = false # public SPA client: PKCE instead of a secret
    explicit_auth_flows                  = ["ALLOW_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]
    allowed_oauth_flows_user_pool_client = true
    allowed_oauth_flows                  = ["code"]
    allowed_oauth_scopes                 = ["openid", "email", "profile"]
    supported_identity_providers         = ["COGNITO", "Google"]
    callback_urls                        = [for o in local.app_origins : "${o}/auth/callback"]
    logout_urls                          = [for o in local.app_origins : "${o}/"]
    prevent_user_existence_errors        = "ENABLED"
    enable_token_revocation              = true
    access_token_validity                = 60
    id_token_validity                    = 60
    refresh_token_validity               = 30
    token_validity_units                 = { access_token = "minutes", id_token = "minutes", refresh_token = "days" }
    read_attributes                      = ["email", "email_verified", "name"]
    write_attributes                     = ["email", "name"]
  }]

  user_groups = [{
    name        = "admin"
    description = "Can toggle chaos/failure-injection switches for the demo"
    precedence  = 1
  }]
}

output "cognito" {
  value = {
    user_pool_id        = module.cognito.id
    client_id           = module.cognito.client_ids[0]
    domain              = "https://${local.cognito_domain_prefix}.auth.${var.region}.amazoncognito.com"
    google_redirect_uri = "https://${local.cognito_domain_prefix}.auth.${var.region}.amazoncognito.com/oauth2/idpresponse"
  }
}
