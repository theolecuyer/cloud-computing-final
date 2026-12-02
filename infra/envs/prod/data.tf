# ---------------------------------------------------------------------------
# Data tier: RDS PostgreSQL 16 (private) fronted by RDS Proxy.
#   - Master password is generated + stored by RDS in Secrets Manager (never in TF state or code).
#   - Clients fetch that secret at cold start (via the Secrets Manager VPC endpoint) and use
#     SCRAM-SHA-256 to the Proxy. IAM DB auth was the first choice, but Learner Lab's LabRole
#     lacks rds-db:connect (verified with iam simulate-principal-policy).
#   - Proxy pools/multiplexes connections so Lambda fan-out can't exhaust Postgres.
# ---------------------------------------------------------------------------

locals {
  db_name     = "formcoach"
  db_username = "formcoach_admin"
}

module "rds" {
  source  = "terraform-aws-modules/rds/aws"
  version = "~> 7.2"

  identifier = "${local.name}-db"

  engine                   = "postgres"
  engine_version           = "16.16"
  family                   = "postgres16"
  major_engine_version     = "16"
  engine_lifecycle_support = "open-source-rds-extended-support-disabled"
  instance_class           = "db.t4g.micro"

  allocated_storage     = 20
  max_allocated_storage = 50
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name  = local.db_name
  username = local.db_username
  port     = 5432

  manage_master_user_password          = true
  manage_master_user_password_rotation = false

  # Network: private DB subnets, reachable only from the Proxy SG.
  create_db_subnet_group = false
  db_subnet_group_name   = module.vpc.database_subnet_group_name
  vpc_security_group_ids = [module.sg_rds.id]
  publicly_accessible    = false
  multi_az               = false # cost; Multi-AZ is a documented production iteration

  create_db_parameter_group = true
  parameters = [
    { name = "rds.force_ssl", value = "1", apply_method = "pending-reboot" }, # static param (already the PG16 default)
    { name = "log_min_duration_statement", value = "500" },                   # log slow queries (>500 ms)
  ]
  create_db_option_group = false

  backup_retention_period = 7
  backup_window           = "08:00-08:30"
  maintenance_window      = "Mon:09:00-Mon:09:30"

  performance_insights_enabled          = true
  performance_insights_retention_period = 7
  create_monitoring_role                = false # Learner Lab: no IAM creation
  monitoring_interval                   = 0

  enabled_cloudwatch_logs_exports = ["postgresql"]

  deletion_protection = true # flip to false before `terraform destroy`
  skip_final_snapshot = true
}

module "rds_proxy" {
  source  = "terraform-aws-modules/rds-proxy/aws"
  version = "~> 4.4"
  create  = !var.paused

  name                   = "${local.name}-proxy"
  engine_family          = "POSTGRESQL"
  vpc_subnet_ids         = module.vpc.database_subnets
  vpc_security_group_ids = [module.sg_rds_proxy.id]

  create_iam_role = false
  role_arn        = local.lab_role_arn

  auth = {
    (local.db_username) = {
      description               = "Master credentials (RDS-managed secret)"
      auth_scheme               = "SECRETS"
      secret_arn                = module.rds.db_instance_master_user_secret_arn
      iam_auth                  = "DISABLED" # LabRole has no rds-db:connect
      client_password_auth_type = "POSTGRES_SCRAM_SHA_256"
    }
  }

  require_tls                  = true
  idle_client_timeout          = 1800
  max_connections_percent      = 90
  max_idle_connections_percent = 50
  connection_borrow_timeout    = 120

  target_db_instance     = true
  db_instance_identifier = module.rds.db_instance_identifier

  manage_log_group            = true
  log_group_retention_in_days = 14
}
