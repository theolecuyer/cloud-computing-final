# Runbook & engineering log

## Session start (Learner Lab)
1. Start lab → AWS Details → AWS CLI → paste into `~/.aws/credentials` `[default]`.
2. `aws sts get-caller-identity`
3. `cd infra/envs/prod && terraform init -backend-config=backend.hcl` (first time / new machine)

## Hurdles log (feeds the retrospective slide)
| Date | Symptom | Root cause | Fix |
|---|---|---|---|
| 2026-11-30 | `terraform apply` on an `aws_s3_bucket` fails: `AccessDenied … s3:GetBucketObjectLockConfiguration … explicit deny in a service control policy` | AWS Academy org SCP denies that one S3 read; the AWS provider reads object-lock config on every bucket refresh | Probed every bucket Get* API (only object-lock denied). Create bucket shells via CLI (`scripts/bootstrap_state.sh`, `terraform_data` local-exec for app bucket); manage all bucket config through `aws_s3_bucket_*` sub-resources that never make that call |
| 2026-11-30 | migrate Lambda → RDS Proxy: `28P01 The IAM authentication failed for the role formcoach_admin` | Network/TLS path was fine; `iam simulate-principal-policy` showed LabRole has **implicitDeny on `rds-db:connect`** (can't edit IAM in Learner Lab) | Proxy `iam_auth = DISABLED`, SCRAM-SHA-256 with the RDS-managed Secrets Manager secret; added a **Secrets Manager interface endpoint** so in-VPC Lambdas fetch it without a NAT. Secret cached per execution environment, refetched once on auth failure (rotation-safe) |

## Verified state (2026-11-30)
- VPC `10.20.0.0/16`, 2 AZs, private + database subnets, **no IGW / no NAT**.
- Interface endpoints: `lambda`, `secretsmanager`.
- RDS `formcoach-db`: PostgreSQL 16.16, db.t4g.micro, encrypted, not public, Performance Insights on, force_ssl.
- RDS Proxy `formcoach-proxy`: TLS required, secret auth, role = LabRole (works).
- Migrations `001_init`, `002_seed` applied via `formcoach-migrate` (13 tables).
- Re-run / inspect: `aws lambda invoke --function-name formcoach-migrate --payload '{"action":"status"}' --cli-binary-format raw-in-base64-out /dev/stdout`
