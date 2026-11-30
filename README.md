# FormCoach

AI gym coach SPA for CS-686 Cloud Computing. Voice set logging, in-browser pose-based form checks, and an adaptive program with plain-English explanations.

- App: https://app.tlecuyer.codes
- API: https://api.tlecuyer.codes/v1
- Plan: [PLAN.md](PLAN.md)

## Layout
| Path | What |
|---|---|
| `infra/` | Terraform (AWS). `bootstrap/` = remote state bucket, `envs/prod/` = the stack, `modules/` = thin wrappers over community modules |
| `frontend/` | Vite + React + TypeScript + shadcn/ui |
| `services/` | Lambda code: `core/` (in VPC), `ai/` (outside VPC), `cognito_triggers/` |
| `ml/` | Fetch + convert Hugging Face Exercise-Correction models to ONNX |
| `db/migrations/` | Plain SQL migrations (applied by the `migrate` Lambda) |
| `docs/` | Runbook, Cloudflare setup checklist, cost model, diagrams |

## Learner Lab session start
1. Start the lab, copy **AWS Details → AWS CLI** into `~/.aws/credentials` (`[default]`).
2. `aws sts get-caller-identity` to confirm.
