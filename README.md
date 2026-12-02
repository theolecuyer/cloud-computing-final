# FormCoach

AI gym coach SPA for CS-686 Cloud Computing. Voice set logging, in-browser pose-based form checks, and an adaptive program with plain-English explanations.

- App: https://app.tlecuyer.codes
- API: https://api.tlecuyer.codes/v1
- Plan: [PLAN.md](PLAN.md)

## Layout
| Path | What |
|---|---|
| `infra/` | Terraform (AWS). `envs/prod/` = the stack, `modules/` = thin wrappers over community modules. State bucket via `scripts/bootstrap_state.sh` |
| `frontend/` | Vite + React + TypeScript + shadcn/ui |
| `services/` | Lambda code: `core/` (in VPC), `ai/` (outside VPC), `cognito_triggers/` |
| `ml/` | Fetch + convert Hugging Face Exercise-Correction models to ONNX |
| `db/migrations/` | Plain SQL migrations (applied by the `migrate` Lambda) |
| `docs/` | Runbook, Cloudflare setup checklist, cost model, diagrams |

## Learner Lab session start
1. Start the lab, copy **AWS Details → AWS CLI** into `~/.aws/credentials` (`[default]`).
2. `aws sts get-caller-identity` to confirm.
3. First time only: `./scripts/bootstrap_state.sh`, then `cd infra/envs/prod && terraform init -backend-config=backend.hcl`.

## Pause / resume (cost)
- `./scripts/pause.sh pause` — removes RDS Proxy + VPC endpoints + warmer, stops RDS (~$0.15/day, data kept).
- `./scripts/pause.sh resume` — ~15–20 min, then check https://app.tlecuyer.codes/status.
