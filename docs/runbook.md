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

## Form models (2026-11-30)
- Source: Exercise-Correction (MIT) @ `202a0a8`, fetched by `ml/vendor/fetch.sh` (sklearn models + scalers + notebooks only; Keras pickles skipped).
- `ml/scan_pickles.py` statically walked every pickle's opcodes (no unpickling): all 9 import only sklearn estimators/StandardScaler + NumPy array helpers → SAFE.
- `ml/convert.py` (isolated Python 3.10 + scikit-learn 1.1.2 + skl2onnx 1.20) → `services/ai/form_model/models/*.onnx` + `features.json`. Scaler is folded into each ONNX graph.
- Golden test, ONNX vs original pickle: **100% identical labels**, max |Δprob| ≤ 4.3e-5, on the authors' squat `test.csv` (853 real rows) + 2,000 synthetic rows per model.
- Label encodings verified against training notebooks (e.g. lunge error: L→0 knee-over-toe, C→1 correct).

## STT benchmark (2026-11-30) — `scripts/stt_bench.py`, 6 synthetic gym phrases (macOS `say`, AAC .m4a like iOS Safari records)
| Engine | Where | Accuracy | Warm inference (median) |
|---|---|---|---|
| faster-whisper **tiny.en** int8 + gym prompt | Lambda arm64 3 GB | 6/6 | 682 ms |
| faster-whisper **tiny.en** | Lambda arm64 **6 GB** (chosen) | 6/6 | **421 ms** |
| faster-whisper tiny.en | Lambda arm64 10 GB | 6/6 | 413 ms (no gain) |
| faster-whisper base.en | Lambda arm64 3 GB | 6/6 | 1,383 ms |
| Moonshine tiny (ONNX) | local Docker | **2/6** (no prompt biasing; looped on "squat 315 for 3") | 79 ms → rejected |
- Cold start: **8.9 s** on the very first invoke (ECR image pull, 490 MB compressed); later cold starts **1.2–1.9 s** (cached layers). First request also paid ~1.1 s lazy PyAV/FFmpeg load → preload at init.
- Number normalisation is handled by Whisper + prompt: "two twenty five for five" → `225 for 5`, "nine and a half" → `9.5`.
- Caveat: synthetic TTS voice; re-run with the user's real recordings (gym noise) on Day 4.

## Gemini API check (2026-11-30) — AI Studio key in GCP project `final-514423`
- New keys can't use Gemini ≤2.5 (`404 … no longer available to new users`).
- `gemini-3.8-flash` / `gemini-flash-latest`: **503 "high demand"**, and the failure took **3.5–8.4 s** to come back.
- `gemini-3.5-flash-lite`: 200 OK in **0.8–2.3 s**, good one-sentence grounded explanations (~40 output tokens). `gemini-flash-lite-latest` similar (1.1–1.2 s).
- Decision: primary model **`gemini-3.5-flash-lite`** (pinned, not a `-latest` alias). LLM gateway timeout must be short (~4 s) because overload errors are slow — fail over to Groq instead of waiting. Good live-demo evidence for the circuit breaker.
- Gotcha: in zsh, `"$m:generateContent"` applies a `:g` history modifier to `$m` — use `${m}` in URLs.

## Auth tier (2026-11-30)
- User pool `us-east-1_fJyvLymq6` (ESSENTIALS, deletion protection on, email as username, 10-char password policy), SPA client (public, no secret, code flow + PKCE, USER_PASSWORD_AUTH + refresh), Google IdP, domain `formcoach-tlecuyer.auth.us-east-1.amazoncognito.com`, `admin` group.
- Turnstile verified server-side by `formcoach-cognito-turnstile` (Pre sign-up + Pre auth, outside VPC). Verified by calling Cognito directly (bypassing the page):
  - SignUp, no token → `PreSignUp failed with error Bot check required`
  - SignUp, forged token → `Bot check failed`; Cloudflare siteverify returned `invalid-input-response`
  - InitiateAuth, forged token → `PreAuthentication failed with error Bot check failed`
  - User pool still had 0 users afterwards.
- Google: `/oauth2/authorize?identity_provider=Google…` → 302 to accounts.google.com with our client id.
- Hurdle: module default `allow_admin_create_user_only = true` made SignUp return "not permitted" → set to false.

## API tier (2026-11-30)
- REST API `formcoach-api` (Regional) built from an OpenAPI 3 doc in HCL (`infra/envs/prod/api.tf`): 11 paths, every method a Lambda proxy integration, Cognito authorizer except `/health` + OPTIONS, body validators (MeUpdate/ProgramStart/SetCreate/SetUpdate), CORS on gateway 4XX/5XX, stage `prod` with X-Ray, JSON access logs, 20 rps / 40 burst.
- curl through API Gateway: `/health` 200; `/me` with no/forged token → **401 with CORS header**; OPTIONS preflight → 204.
- `scripts/api_smoke.py` (Lambda→Proxy→RDS with authorizer-shaped claims): 21/21 pass; warm 100–250 ms, cold ~850 ms. Idempotency-Key dedups workouts + sets.
- Bug found by smoke test: PATCH /sets validated DB `Decimal` defaults as non-numbers → normalise to float/int.
- Hurdles: (1) jsonencode emitted `"Condition": null` → API GW rejected the resource policy → merge() the condition in only when locked. (2) S3 BPA rejected the Cloudflare-IP bucket policy as "public" because of Cloudflare's IPv6 /29 → S3 website endpoints are IPv4-only, so the policy now lists only Cloudflare IPv4 ranges; all 4 BPA settings stay ON.

## Edge verification (2026-11-30) — demo evidence
| Request | Result |
|---|---|
| `http://app.tlecuyer.codes/` | 301 → `https://app.tlecuyer.codes/` (Always Use HTTPS) |
| `https://app.tlecuyer.codes/` | 200 via Cloudflare |
| `http://app.tlecuyer.codes.s3-website-us-east-1.amazonaws.com/` (raw S3) | **403** (bucket policy: Cloudflare IPv4 only) |
| TLS 1.1 to app | refused (min TLS 1.2); TLS 1.3 OK |
| `https://api.tlecuyer.codes/v1/health` | 200 via Cloudflare (`server: cloudflare`, Full (strict) to API GW + ACM cert) |
| `http://api.tlecuyer.codes/...` | 301 → https |
| `https://3fbia6nw19.execute-api.us-east-1.amazonaws.com/prod/health` (raw execute-api) | **403 Forbidden** (default endpoint disabled) |
| API GW regional domain hit directly (bypassing Cloudflare) | **403** "no resource-based policy allows execute-api:Invoke" (Cloudflare-IP resource policy) |
- Note: lock took ~1 min to propagate after apply.
- Gotcha: macOS cached the negative DNS answer for `api` from before C3 existed → test with `curl --resolve api.tlecuyer.codes:443:<cf ip>` (or `sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder`).

## Learner Lab session expiry takes the API down (2026-11-30)
- Symptom: `https://api.tlecuyer.codes/v1/health` → **500 `{"message": "Internal server error"}`** while `/v1/me` still → 401 and the 403 origin locks still worked.
- Evidence: CLI calls failed with `ExpiredTokenException` (lab session ended). CloudWatch showed exactly 1 Lambda `Errors` + 1 API GW `5XXError` in that window and **no Lambda log stream** for it (code never ran). After restarting the lab: same request → 200, no code change.
- Root cause: AWS Academy suspends the account between lab sessions; API GW → Lambda invocation fails. Authorizer 401s and policy 403s are answered by API Gateway itself, so they kept working.
- Operational constraint (retrospective slide): **the lab session must be running during the demo** → morning-of checklist step 1. A real account wouldn't have this.
- Also seen in access logs: an internet scanner requested `/v1/.env` → 403 "Missing Authentication Token" within hours of the domain going live.

## First real end-to-end sign-up (2026-11-30) — demo evidence
- Browser: app.tlecuyer.codes → Sign up (Turnstile passed invisibly in Managed mode) → email code → Sign in → onboarding → program started.
- Cognito: user `CONFIRMED`, `email_verified=true`.
- Turnstile trigger log: `passed PreSignUp_SignUp hostname=app.tlecuyer.codes` and `passed PreAuthentication_Authentication hostname=app.tlecuyer.codes` (hostname check enforced server-side).
- API GW access log for the session: CORS preflights 204 → `GET /me` 200 → `GET /programs/current` 404 (no program yet → onboarding) → `GET /programs/templates` 200, `GET /exercises` 200 → `POST /programs` **201**.
- Not yet exercised: Google federated sign-in from the browser.

## Lab expired mid-`terraform apply` (2026-11-30 → recovered 2026-12-02)
- Symptom: apply created the LLM gateway + SSM key, then `failed to upload state … explicit deny … voc-cancel-cred`; migrate invoke denied by SCP; lock not released.
- Terraform wrote the up-to-date state to `infra/envs/prod/errored.tfstate` (serial 23 vs 21 in S3, same lineage).
- Recovery: read lock ID from `prod/terraform.tfstate.tflock` → `terraform force-unlock <id>` → `terraform state push errored.tfstate` → `terraform apply` (finished routes + migration 003) → `terraform plan` = no changes → deleted errored.tfstate.
- Also: AWS Academy's copied credentials block had no `[default]` header → "Unable to parse config file".
- Lesson: start long applies at the beginning of a lab session (sessions are ~4 h).

## Day 3 backend verification (2026-12-02)
- `tests/test_adapt.py`: 16/16 (progress, small step, RPE hold, form-first hold, miss → hold → deload rounded DOWN, warm-up sets ignored, Epley e1RM, fallback text, half-up rounding).
- `scripts/api_smoke.py`: complete → squat 185→195 `progress`, bench `not_performed`, row 115→115 `missed_hold`; complete is idempotent; logging into a completed workout → 409.
- Explanation: core (VPC) → Lambda VPC endpoint → `formcoach-llm-gateway` → Gemini `gemini-3.5-flash-lite` 737 ms (2.8 s incl. gateway cold start); stored on the adjustment, repeat call 123 ms from DB. Grounded: only cites weights/rules from the trace.

## Day 4 backend: form check + voice (2026-12-02)
### Third-party model validation (form)
- Squat stage model on the authors' labelled test set (853 real frames): **99.4 % argmax accuracy**, but under-confident on "down" (median p = 0.66, p10 = 0.63; "up" median 0.74).
- Coverage vs accuracy: thr 0.70 → 47 % coverage (notebook default discarded most "down" frames); **thr 0.60 → 96 % coverage, 100 % accuracy on covered** → override recorded in `analysis.THRESHOLD_OVERRIDES` (model_version `+rules-v1.1`).
- `tests/test_form_analysis.py` stitches genuine up/down frames into a 3-rep sequence → 3 reps detected.

### ONNX Runtime vs Lambda arm64 (hurdle)
- Symptom: form-model container → `Runtime.ExitError signal: aborted` at init; log: `Error in cpuinfo: failed to parse the list of possible processors in /sys/devices/system/cpu/possible` then `OnnxRuntimeException … Attempt to use DefaultLogger but none has been registered`.
- Root cause: ONNX Runtime's ARM cpuinfo probe can't read `/sys/devices/system/cpu/*` in Lambda's arm64 sandbox and tries to log before its logger exists → `terminate`. Happens at import, so session thread settings don't help; reproduced with ORT 1.23.2 and 1.19.2. Docker on macOS exposes those files, so local tests passed.
- Fix: form-model Lambda runs on **x86_64** (`public.ecr.aws/lambda/python:3.12`, built with `push_image.sh … linux/amd64`). STT stays arm64 (CTranslate2 is fine there).
- After: warm-up OK; API `POST /form-analyses` 655 ms incl. **102 ms inference**; cues via Gemini ~0.9 s, grounded on per-rep labels/angles.

### Voice
- `tests/test_voiceparse.py`: 23/23 (gym-speak numbers, units, RPE, "same weight", low-confidence cases).
- `scripts/ai_smoke.py`: self-hosted Whisper tiny.en warm **~0.45–0.49 s**, end-to-end server **~0.5–0.6 s**, parser=rules for all 4 phrases. First call cold: 6.5 s STT (no Groq key yet → hedge couldn't fire; with Groq the hedge caps this near 1.5 s + Groq).

## Stale VPC-endpoint connection → 500 on first form check (2026-12-02)
- Symptom: browser form check (bicep demo clip) → `500` "Something went wrong"; MediaPipe side fine.
- Log: `botocore.exceptions.SSLError … lambda.us-east-1.amazonaws.com … formcoach-form-model/invocations [SSL: UNEXPECTED_EOF_WHILE_READING]`.
- Root cause: the warm API Lambda reused a pooled HTTPS connection to the Lambda **interface VPC endpoint** that had been idle for hours; endpoints drop idle connections (~350 s) without notice. The boto3 client had `retries=0`, so it failed instead of reconnecting.
- Fix: `retries={"mode": "standard", "max_attempts": 3}` + `tcp_keepalive=True` on the core→Lambda client; unreachable model now → **503** "temporarily unavailable" (metric `ModelUnavailable`) instead of a generic 500.

## Day 5: observability + resilience (2026-12-02)
- `GET /v1/status`: parallel probes → database 8 ms, form model 165 ms, STT 163 ms (warm), Gemini 442 ms; overall `degraded` because Groq has no key (correct behaviour). Rule: down = DB unreachable; degraded = any AI dependency/provider failing.
- `PUT /v1/admin/chaos` (Cognito `admin` group only; non-admin → 403). Stored in `app_settings`, read by every core Lambda and passed to the gateway.
- EventBridge `formcoach-warmer` every 5 min → api (synthetic GET /health), llm-gateway, stt, form-model.
- Dashboard `formcoach-prod` (15 widgets: API, Lambda, AI latency/resilience, RDS, **RDS Proxy client vs DB connections**, Logs Insights cold starts + recent errors).
- 15 alarms → SNS topic `formcoach-alerts` (email subscription created when `alarm_email` is set).
- **Chaos drill** (no Groq key yet): Gemini down → explanation served by rule-based fallback in 230 ms; self-hosted STT down → 503 "Couldn't transcribe… type the set in" in 173 ms; restored → voice OK via self-hosted (~1 s).

## Cost pause (2026-12-02)
- Idle cost was ~$2.30/day: RDS Proxy ~$0.72, 2 interface endpoints × 2 AZ ~$0.96, RDS t4g.micro + storage ~$0.46, dashboard/alarms/secret/ECR ~$0.20. Lambda, API GW, S3, Cognito ≈ $0 at this traffic.
- `paused = true` (settings.auto.tfvars.json) removes RDS Proxy, VPC endpoints and the warmer; RDS is **stopped** (data kept). Paused cost ≈ $0.15/day (RDS storage + dashboard/alarms/secret/ECR).
- While paused the SPA loads but API calls needing the DB/AI fail (core Lambdas have no proxy/endpoints).
- **Resume:** start a Learner Lab session, then `./scripts/pause.sh resume` (starts RDS, waits until available, sets paused=false, terraform apply). ~15–20 min. Check `https://app.tlecuyer.codes/status`.
- **Pause again:** `./scripts/pause.sh pause`.
- AWS auto-starts a stopped RDS instance after 7 days.
- Cost talking point: the always-on network/pooling layer (Proxy + endpoints) costs ~3.6× the database itself at this scale — a real trade-off vs. NAT ($0.045/h + data) or public-subnet Lambdas.
