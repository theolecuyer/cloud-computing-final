# Runbook & engineering log

## Session start (Learner Lab)
1. Start lab → AWS Details → AWS CLI → paste into `~/.aws/credentials` `[default]`.
2. `aws sts get-caller-identity`
3. `cd infra/envs/prod && terraform init -backend-config=backend.hcl` (first time / new machine)

## Hurdles log (feeds the retrospective slide)
| Date | Symptom | Root cause | Fix |
|---|---|---|---|
| 2026-11-30 | `terraform apply` on an `aws_s3_bucket` fails: `AccessDenied … s3:GetBucketObjectLockConfiguration … explicit deny in a service control policy` | AWS Academy org SCP denies that one S3 read; the AWS provider reads object-lock config on every bucket refresh | Probed every bucket Get* API (only object-lock denied). Create bucket shells via CLI (`scripts/bootstrap_state.sh`, `terraform_data` local-exec for app bucket); manage all bucket config through `aws_s3_bucket_*` sub-resources that never make that call |
