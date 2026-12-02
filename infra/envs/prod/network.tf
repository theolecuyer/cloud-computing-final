# ---------------------------------------------------------------------------
# Network tier: private-only VPC across 2 AZs. No IGW, no NAT.
#   - "private" subnets  → in-VPC "core" Lambdas + interface endpoints
#   - "database" subnets → RDS + RDS Proxy
# Internet-bound work (LLM APIs, Groq, Turnstile) runs in Lambdas OUTSIDE the VPC;
# core Lambdas reach them through the Lambda interface endpoint (PLAN.md §2.1).
# ---------------------------------------------------------------------------

locals {
  vpc_cidr = "10.20.0.0/16"
  azs      = ["us-east-1a", "us-east-1b"]
}

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 6.9"

  name = local.name
  cidr = local.vpc_cidr
  azs  = local.azs

  private_subnets  = ["10.20.1.0/24", "10.20.2.0/24"]
  database_subnets = ["10.20.21.0/24", "10.20.22.0/24"]

  # No public subnets → module creates no Internet Gateway. No NAT on purpose (cost + zero egress path).
  enable_nat_gateway = false

  create_database_subnet_group           = true
  create_database_subnet_route_table     = true
  create_database_internet_gateway_route = false

  # Required for interface-endpoint private DNS (lambda.us-east-1.amazonaws.com → endpoint ENI).
  enable_dns_hostnames = true
  enable_dns_support   = true

  # Lock down the default SG (nothing should use it).
  manage_default_security_group  = true
  default_security_group_ingress = []
  default_security_group_egress  = []
}

# --- Security groups (SG-to-SG references on ingress; CIDR-scoped egress avoids reference cycles) ---

module "sg_lambda_core" {
  source  = "terraform-aws-modules/security-group/aws"
  version = "~> 6.0"

  name        = "${local.name}-lambda-core"
  description = "Core Lambdas in VPC: may only talk to RDS Proxy and VPC endpoints"
  vpc_id      = module.vpc.vpc_id

  egress_rules = {
    postgres = { from_port = 5432, to_port = 5432, cidr_ipv4 = local.vpc_cidr, description = "Postgres via RDS Proxy" }
    https    = { from_port = 443, to_port = 443, cidr_ipv4 = local.vpc_cidr, description = "HTTPS to VPC interface endpoints" }
  }
}

module "sg_vpce" {
  source  = "terraform-aws-modules/security-group/aws"
  version = "~> 6.0"

  name        = "${local.name}-vpce"
  description = "Interface VPC endpoints: HTTPS from core Lambdas only"
  vpc_id      = module.vpc.vpc_id

  ingress_rules = {
    core = { from_port = 443, to_port = 443, referenced_security_group_id = module.sg_lambda_core.id, description = "From core Lambdas" }
  }
}

module "sg_rds_proxy" {
  source  = "terraform-aws-modules/security-group/aws"
  version = "~> 6.0"

  name        = "${local.name}-rds-proxy"
  description = "RDS Proxy: Postgres from core Lambdas; to the DB subnets"
  vpc_id      = module.vpc.vpc_id

  ingress_rules = {
    core = { from_port = 5432, to_port = 5432, referenced_security_group_id = module.sg_lambda_core.id, description = "From core Lambdas" }
  }
  egress_rules = {
    for i, cidr in module.vpc.database_subnets_cidr_blocks :
    "rds-${i}" => { from_port = 5432, to_port = 5432, cidr_ipv4 = cidr, description = "To RDS" }
  }
}

module "sg_rds" {
  source  = "terraform-aws-modules/security-group/aws"
  version = "~> 6.0"

  name        = "${local.name}-rds"
  description = "RDS Postgres: only reachable from RDS Proxy"
  vpc_id      = module.vpc.vpc_id

  ingress_rules = {
    proxy = { from_port = 5432, to_port = 5432, referenced_security_group_id = module.sg_rds_proxy.id, description = "From RDS Proxy" }
  }
}

# --- Interface endpoints: core Lambdas reach Lambda (AI tier) and Secrets Manager without a NAT ---

module "vpc_endpoints" {
  source  = "terraform-aws-modules/vpc/aws//modules/vpc-endpoints"
  version = "~> 6.9"

  vpc_id             = module.vpc.vpc_id
  security_group_ids = [module.sg_vpce.id]

  endpoints = var.paused ? {} : {
    lambda = {
      service             = "lambda"
      subnet_ids          = module.vpc.private_subnets
      private_dns_enabled = true
      tags                = { Name = "${local.name}-lambda-vpce" }
    }
    # Core Lambdas read the RDS-managed DB secret without internet access.
    secretsmanager = {
      service             = "secretsmanager"
      subnet_ids          = module.vpc.private_subnets
      private_dns_enabled = true
      tags                = { Name = "${local.name}-secretsmanager-vpce" }
    }
  }
}
