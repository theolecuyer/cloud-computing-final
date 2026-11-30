# FormCoach: AI Gym Coach, Final Project Plan (CS-686)

**Domain:** `tlecuyer.codes` → app at `https://app.tlecuyer.codes`, API at `https://api.tlecuyer.codes`
**Presentation:** about one week out (assumed **Mon Dec 7, 2026**; adjust §7 if different)
**Account:** AWS Academy Learner Lab (all compute uses the pre-made `LabRole`, so we create no IAM)
**Inspiration:** Arrow (mobile workout logger with levels/streaks), reimagined as a mobile-first responsive web SPA.

---

## 0. Hard constraints

| Constraint | Source | How we satisfy it |
|---|---|---|
| No PaaS / turnkey deploy (Amplify, Firebase, Vercel, Netlify, Beanstalk, App Runner…) | Spec, Day 1 | Every tier is a raw AWS/Cloudflare primitive declared in **Terraform**. No Amplify JS libraries either: auth uses AWS SDK v3 + Cognito OAuth2 endpoints. |
| AWS (+ GCP) only; any external AI API allowed | Instructor | All infra on AWS. Gemini primary LLM (AI Studio key). **Groq** backup. |
| S3 static frontend | Spec | `app.tlecuyer.codes` S3 website bucket. |
| Cloudflare DNS, CDN, TLS, HTTPS-only, DDoS L3/4 + L7, WAF, Turnstile | Spec | **Configured manually by you** in the Cloudflare dashboard by following `docs/cloudflare-setup.md` (a checklist I write), and **shown in the dashboard live**. Terraform outputs the values you need (S3 website endpoint, API GW regional domain, ACM validation CNAMEs). |
| Cognito email/password + ≥1 OAuth/OIDC IdP | Spec | User Pool + Google IdP. |
| API Gateway + Lambda, **REST** | Spec | API Gateway **REST API** (v1), Cognito authorizer. |
| Managed relational DB | Spec | RDS PostgreSQL 16. |
| External ML/LLM API is core | Spec | Gemini/Groq turn model output + metrics into coaching language and parse voice. |
| Self-hosted models (approved) | Instructor | **HF Exercise-Correction** models (form) and a small **Whisper / Moonshine** model (STT), each in a Lambda container image from ECR. |
| Transcribe, Comprehend, Polly, Translate, Lex unavailable | Day 21 slides | Self-hosted STT with **Groq Whisper** fallback. |
| IaC allowed but **not** Wow Factor | Spec | Terraform is for speed and reproducibility. Wow comes from **observability + resilience + polish**. Console evidence is still shown live (Terraform doesn't replace it). |
| Show every requirement in 10 min | Spec | §9 evidence checklist. |

---

## 1. Product scope (cut for a 1-week build)

### 1.1 Value proposition
A pocket strength coach: **log sets by voice**, **get form feedback from your phone camera**, and **have the program adapt** to your performance, with plain-English explanations of every change.

### 1.2 MVP (must ship)
1. **Auth**: email/password (+ Turnstile), Google sign-in, sign-out, forgot password.
2. **Onboarding**: pick a template (3-day full-body linear progression), enter starting weights. lb default, kg toggle.
3. **Today**: prescribed exercises/sets/reps/load, check off sets, edit.
4. **Voice logging**: hold-to-talk → "225 for 5 at RPE 8" → parsed set card → confirm.
5. **Form check: squat, lunge, plank, bicep curl** (every exercise the HF model covers): live camera, skeleton overlay, rep counter (hold timer for plank), then per-rep report + LLM coaching cues.
6. **Adaptive program**: completing a workout updates next session's loads by the rules in §4.4, with a "Why your plan changed" card.
7. **History + progress**: workouts list, estimated-1RM chart per lift. **Streak + PR badges** (light Arrow-style gamification).
8. **Status page**: live health of every dependency (wow item).

### 1.3 Stretch (only if MVP is done by Day 5)
Offline set queue. PWA install. Geometry-only checks for lifts the HF model doesn't cover (bench, deadlift, OHP, row).

### 1.4 Out of scope
Social feed, payments, nutrition, native apps.

---

## 2. Architecture

```
 Browser SPA (React + shadcn/ui)                       Cloudflare (Terraform-managed)
  - MediaPipe PoseLandmarker (WASM/GPU) ──HTTPS──▶  DNS · CDN cache · Edge TLS · Always HTTPS + HSTS
  - MediaRecorder (audio)                           WAF managed + custom rules · Rate limit · DDoS L3/4/L7 · Turnstile
                                                        │ app.tlecuyer.codes            │ api.tlecuyer.codes
                                                        ▼                               ▼
                                    S3 website bucket "app.tlecuyer.codes"   API Gateway REST (Regional custom domain, ACM)
                                    policy: Cloudflare IPs only              resource policy: Cloudflare IPs only
                                                                             default execute-api endpoint disabled
                                                                             Cognito authorizer · validation · throttling
                                                                                        │
   ┌──────────────────────────── VPC 10.20.0.0/16, 2 AZs, private subnets, NO internet route ──────────────────────┐
   │  core Lambdas (Python 3.12, zip, arm64): api router · adapt · status · migrate · cognito triggers*           │
   │         │ psycopg (conn reuse) ──▶ RDS Proxy ──▶ RDS PostgreSQL 16 (private, encrypted, PI on)                │
   │         │ lambda:Invoke via Lambda **interface VPC endpoint**                                                │
   └─────────┼───────────────────────────────────────────────────────────────────────────────────────────────────┘
             ▼ (outside VPC = internet egress without a NAT Gateway)
   AI Lambdas:  llm-gateway (zip)      → Gemini ↔ Groq failover, circuit breaker, JSON schema output
                form-model (container) → HF Exercise-Correction models (sklearn → ONNX) + geometry metrics
                stt (container)        → faster-whisper tiny.en/base.en int8 OR Moonshine-tiny (ONNX) → fallback Groq Whisper
   Secrets: SSM Parameter Store SecureString · Observability: CloudWatch (logs/metrics/dashboard/alarms), X-Ray, SNS email
   * Turnstile-verifying Cognito triggers sit OUTSIDE the VPC (they need to reach Cloudflare siteverify)
```

### 2.1 Key decisions (each one is a Q&A talking point)
| Decision | Choice | Trade-off |
|---|---|---|
| Pose estimation | In-browser MediaPipe | 30 fps real time is impossible over the network. Video never leaves the phone (privacy). Only about 33 landmarks × frames go up. |
| Form "intelligence" | **HF pretrained models** on landmarks + deterministic geometry + LLM narration | No training. Models are tiny (KB–MB), so cold starts are fast. The LLM only narrates structured facts. |
| HF pickles → ONNX | Convert once offline in an isolated venv (`skl2onnx`) and ship `.onnx` | Loading third-party pickles = arbitrary code execution risk, and they're pinned to old sklearn. ONNX is safe, fast, and version-independent. A good security talking point. |
| STT on Lambda | Small model baked into the image, arm64, 3 GB memory, kept warm | See §4.3. Groq Whisper fallback guarantees speed. EC2 GPU rejected on cost (talk about it on the cost slide). |
| LLM | Gemini Flash primary, Groq fallback, circuit breaker + cache | One vendor outage ≠ app outage. This is the live chaos demo. |
| Lambda ↔ RDS | RDS Proxy | Lambda fan-out exhausts Postgres connections. The rubric names pooling explicitly. |
| No NAT | core (VPC) / AI (non-VPC) split joined by a Lambda interface endpoint | NAT GW ≈ $33/mo + data. The DB tier has zero internet path. |
| API type | REST API (v1) | Cognito authorizer, resource policies, request validators, usage plans. HTTP API lacks resource policies. |
| Edge | Cloudflare proxies both origins, and origins only accept Cloudflare IPs | No WAF bypass. **Demo `curl` direct to origin → 403.** |
| TLS | Zone Full (strict). `app` host Flexible via Config Rule (S3 website endpoints are HTTP-only) | Honest trade-off. Future: CloudFront + OAC. |
| Turnstile | Verified **server-side** in Cognito Pre-sign-up / Pre-auth triggers | Client-only widget is bypassable. |
| IaC | Terraform for AWS, **community modules first**, raw resources only where no module fits. Cloudflare configured by hand. | Fast, repeatable, and tear-down-able inside Learner Lab's budget. Doing the edge by hand also means you know every Cloudflare screen for the demo. |

### 2.2 Data flows
1. **Email sign-in**: Turnstile token → `SignUp`/`InitiateAuth` with `ClientMetadata` → trigger calls `siteverify` → allow/deny.
2. **Google sign-in**: Cognito `/oauth2/authorize?identity_provider=Google` (Auth Code + **PKCE**) → callback → `/oauth2/token`. Post-confirmation trigger creates the `users` row.
3. **Voice**: hold-to-talk, webm/opus ≤ 8 s → `POST /v1/voice-logs` (base64) → core → `stt` (budget 4 s), falling back to Groq Whisper → **rules parser** → LLM JSON parser only if ambiguous → returns `{exercise, weight, unit, reps, rpe, confidence}` → user confirms → `POST /sets`.
4. **Form check**: camera → MediaPipe (≈30 fps) → client rep counter + overlay → set ends → `POST /v1/form-analyses {exercise, fps, frames:[33×(x,y,z,vis)]}` (downsampled to 15 fps, gzip) → core → `form-model` (HF stage/error models + geometry) → `llm-gateway` (cues) → RDS → report.
5. **Adapt**: `POST /v1/workouts/{id}/complete` → rules (§4.4) → `rule_trace` → LLM explanation (grounded on the trace only) → stored and shown.

---

## 3. Data model (PostgreSQL 16)
```
users(id uuid pk, cognito_sub unique, email, display_name, unit_pref default 'lb', created_at)
exercises(id, slug unique, name, category, form_check_supported bool)
program_templates(id, name, days_per_week, definition jsonb)
user_programs(id, user_id, template_id, started_at, active)
prescriptions(id, user_program_id, exercise_id, session_index, sets, reps, load_lb numeric, target_rpe)
workouts(id, user_id, user_program_id, session_index, started_at, completed_at)
set_logs(id, workout_id, exercise_id, set_no, load_lb, reps, rpe, source enum(manual,voice,form), idempotency_key unique)
voice_logs(id, user_id, set_log_id null, transcript, parsed jsonb, parser enum(rules,llm), stt_provider, latency_ms)
form_analyses(id, user_id, set_log_id null, exercise_id, model_version, rep_count, summary jsonb, llm_feedback, llm_provider)
form_reps(id, form_analysis_id, rep_no, depth_deg, ecc_ms, con_ms, stance_ratio, knee_ratio, labels text[], score)
program_adjustments(id, user_program_id, workout_id, changes jsonb, rule_trace jsonb, explanation, llm_provider)
ai_calls(id, user_id, kind, provider, model, latency_ms, tokens_in, tokens_out, ok, error, created_at)
llm_cache(prompt_hash pk, response jsonb, created_at)
```
Store weights canonically in **lb** (the user's unit); convert for display. Ownership is enforced in every query. Plain SQL migrations are applied by the `migrate` Lambda, which Terraform invokes after apply via `aws_lambda_invocation`.

---

## 4. ML / algorithms

### 4.1 Form model: Hugging Face **Exercise-Correction** (no training)
- Source: HF Space `randomshit11/yoga`, mirror of GitHub `NgoQuocBao1010/Exercise-Correction`, **MIT license** (credit on a slide). Pretrained on **MediaPipe Pose landmarks**.
- What it gives us per exercise:
  | Exercise | ML models (pretrained) | Rule-based checks (from the project) |
  |---|---|---|
  | **Squat** | Stage classifier up/down: `core/squat_model/model/LR_model.pkl` | Feet placement (ankle-width / shoulder-width ratio), knee placement (knee-width / ankle-width per stage) |
  | Lunge | Stage `model/sklearn/stage_LR_model.pkl`; **knee-over-toe** error `err_LR_model.pkl` + `model/input_scaler.pkl` | Knee angle 60–135° at bottom |
  | Plank | Error classifier (correct / high back / low back) `LR_model.pkl` + `input_scaler.pkl` | — |
  | Bicep curl | **Lean-back** classifier `KNN_model.pkl`/`RF_model.pkl` + `input_scaler.pkl` | Loose upper arm > 40°, weak peak > 60° |
- **Integration steps**:
  1. `ml/vendor/fetch.sh` downloads only the sklearn `.pkl`, the scaler files, and the feature-defining notebooks (`1.counter_model.ipynb`, `1.data.ipynb`, …) at a pinned commit (`97e3689…`).
  2. Read the notebooks to extract the **exact feature column order** (landmark names × x,y,z,visibility) and the squat ratio thresholds. Record them in `ml/FEATURES.md`.
  3. `ml/convert.py` runs in an isolated Python 3.10 venv with `scikit-learn==1.1.2` + `skl2onnx`, converts each model + scaler to ONNX, and golden-tests ONNX output against pickle output on the bundled `test.csv`.
  4. Ship only `.onnx` + `features.json` inside the `form-model` container (Python 3.12 + `onnxruntime` + `numpy`, ≈150 MB image).
  5. Keras `.pkl` models are **skipped** (they'd pull in TensorFlow). The sklearn models are enough.
- **Compatibility**: browser `@mediapipe/tasks-vision` PoseLandmarker outputs the same 33-landmark BlazePose topology with normalized x,y,z,visibility as the Python MediaPipe the models were trained on. Verify with one golden clip run through both.
- **Our own deterministic metrics** (geometry, not training): knee angle ∠(hip,knee,ankle), hip angle, torso lean, **depth** (hip below knee at bottom), **tempo** (eccentric/concentric ms between stage transitions from the HF stage model), and velocity-loss across reps.
- **LLM narration**: `form-model` returns structured JSON (per rep: stage timings, depth, HF error labels, ratios, confidence). `llm-gateway` turns it into 2–3 prioritized, plain-English cues. The prompt forbids inventing numbers that aren't in the JSON.

### 4.2 Client rep counting (live overlay)
One-Euro filter on landmarks, then knee-angle state machine with hysteresis (STANDING > 160°, BOTTOM < 120°, ≥ 0.4 s between reps) for the live counter. The **server's HF stage model is authoritative** for the saved report. Camera-quality gate: warn if mean visibility < 0.6 or the body isn't fully in frame.

### 4.3 Speech-to-text on Lambda (speed plan)
Utterances are 2–5 s, so we use a **tiny** model, never large ones (the 10 s per clip reports online are for large-v3-turbo).
- Candidates (benchmark both on Day 1, keep the faster one that's accurate on our 20-phrase test set):
  - `faster-whisper` **`tiny.en` / `base.en` int8** (CTranslate2), `beam_size=1`, `language="en"`, `vad_filter=True`, `initial_prompt="225 for 5, RPE 8, squat, bench, deadlift, pounds, kilos"` (biases toward gym vocab).
  - **Moonshine tiny** (`UsefulSensors/moonshine-tiny` on HF, ONNX, built for short-utterance edge ASR).
- Lambda settings: arm64, **3008 MB+ memory** (more memory = more vCPU), model baked into the image at build (no download at cold start), image kept slim (no torch).
- Cold-start mitigation: EventBridge **warmer** every 5 min (Terraform), plus **provisioned concurrency = 1 during the demo window** (toggle variable). Try SnapStart for container images if Learner Lab allows it.
- Latency budget: **hedged request**. If `stt` hasn't answered within 1.5 s, the core also calls **Groq `whisper-large-v3-turbo`** (≈ sub-second) and takes the first result (see §4.7). The response records which provider served it, for the dashboard.
- **Measured (Day 1):** tiny.en warm **≈ 420 ms** at 6 GB arm64 (680 ms at 3 GB; base.en 1.4 s; Moonshine rejected for accuracy). Cold start 1.2–1.9 s once the image is cached (8.9 s first-ever pull). See docs/runbook.md.

### 4.4 Adaptive programming (deterministic; the LLM only explains)
- e1RM (Epley, RPE-adjusted): `e1RM = w × (1 + (reps + (10 − RPE))/30)`.
- Per exercise after each session:
  - All sets hit reps, avg RPE ≤ target, no form flags on > 30 % of reps → **+5 lb upper / +10 lb lower** (kg: 2.5/5).
  - Reps hit but RPE > target + 1 **or** form flags > 30 % → **hold** (form first).
  - Missed reps two sessions in a row → **deload 10 %** (rounded to the nearest 5 lb).
- Every decision writes a `rule_trace`. The LLM explains only that trace. Pitch: *"the algorithm decides, the LLM explains."*

### 4.5 Voice parsing
Rules first (number words → digits, `W for R`, `R at W`, `W x R`, `RPE n`, unit words, exercise aliases, "same as last set"). LLM with strict JSON schema only when confidence is low. Pydantic validation. The dashboard shows the rules-vs-LLM share.

### 4.6 LLM gateway resilience
Order `[gemini, groq]` (swappable via SSM). Gemini model **`gemini-3.5-flash-lite`** (Flash returned slow 503s under load on Day 1). **4 s** timeout, 1 jittered retry, per-provider **circuit breaker** (open after 3 failures in 60 s, half-open after 30 s), `llm_cache` (7-day TTL), final fallback = templated text from the structured data. EMF metrics: `LLMLatency`, `LLMFallback`, `LLMError` per provider. **Chaos switch**: SSM param `/formcoach/chaos` (`{"gemini":"down","stt":"down"}`), read with a 30 s cache and admin-only toggle in the UI.

### 4.7 Latency budget (estimates; Day 1 spikes replace them with measured numbers)
Times are **after the user finishes** (stops the set / releases the mic button). "Warm" = containers already running.

**Form check (squat, 5 reps, ~20 s set)**
| Step | Warm | Cold |
|---|---|---|
| MediaPipe pose in browser | 0 (runs live during the set, ~15–40 ms/frame on a phone) | model download ~1–2 s once, at page open |
| Upload landmarks (~300 frames × 33 × 4 floats, gzipped ~80–150 KB) | 0.1–0.5 s | same |
| Cloudflare → API GW → core Lambda | 50–150 ms | +0.5–1 s (VPC Lambda + DB connect) |
| core → `form-model` invoke + ONNX inference + geometry | 30–100 ms (the model itself is < 10 ms) | +1–3 s (container init) |
| Write to RDS via Proxy | 10–30 ms | — |
| **Metrics + per-rep flags on screen** | **≈ 0.3–0.8 s** | ≈ 2–5 s |
| LLM coaching cues (Gemini Flash ~150 words; Groq is often faster) | +1–3 s | same |
| **Full report incl. cues** | **≈ 1.5–4 s** | ≈ 4–8 s |

**Two-phase response**: `POST /form-analyses` returns the deterministic report immediately. The client then calls `POST /form-analyses/{id}/cues` (LLM) and a skeleton fills in. So the *perceived* wait is under 1 s, and an LLM slowdown never blocks the core result.

**Voice log (~3 s utterance)**
| Step | Warm | Cold |
|---|---|---|
| Upload audio (~30–60 KB opus) | 0.1–0.3 s | same |
| STT self-hosted `tiny.en` int8 (3 GB arm64) | ~0.3–1 s (`base.en` ~2×) | +3–10 s (big image + model load) |
| STT Groq Whisper fallback | ~0.3–0.8 s | — |
| Rules parser | < 1 ms | — |
| LLM parse (only when ambiguous, ~10–20 % of phrases) | +0.5–1.5 s | — |
| **Parsed set card on screen** | **≈ 0.6–1.5 s** | capped ≈ 2–2.5 s by the hedge below |

**Hedged STT**: if the self-hosted model hasn't answered in **1.5 s**, the core Lambda also fires Groq and takes whichever finishes first. This caps worst-case latency without giving up self-hosting (the dashboard shows the split).

**Complete workout → plan change**: rules + SQL < 150 ms, so the new loads show instantly. The "why" explanation streams in 1–3 s later (same two-phase pattern).

Keep-warm: EventBridge pings every 5 min, plus provisioned concurrency = 1 on `stt` and `form-model` in `demo_mode`. The load test (Day 5) records real p50/p95 for the "Observability" slide.

---

## 5. REST API (`https://api.tlecuyer.codes/v1`)
Defined as an **OpenAPI 3 document** (`infra/api/openapi.yaml.tftpl`) with `x-amazon-apigateway-integration` extensions, fed to `aws_api_gateway_rest_api.body`. One file is the API contract, the docs, and the infra.

| Method | Path | Notes |
|---|---|---|
| GET | /health | public |
| GET | /status | deep health of DB, Proxy, LLMs, STT, form model |
| GET/PUT | /me | profile, units |
| GET | /programs/templates | |
| POST | /programs | start program |
| GET | /programs/current | incl. next prescriptions |
| GET/POST | /workouts | POST requires `Idempotency-Key` |
| GET | /workouts/{id} | |
| POST | /workouts/{id}/sets | `Idempotency-Key` |
| PATCH/DELETE | /sets/{id} | |
| POST | /workouts/{id}/complete | adapt + explanation |
| POST | /voice-logs | audio → transcript + parsed set |
| POST/GET | /form-analyses, /form-analyses/{id} | deterministic report, returned fast |
| POST | /form-analyses/{id}/cues | LLM coaching cues (phase 2) |
| POST | /workouts/{id}/explanation | LLM "why your plan changed" (phase 2) |
| GET | /progress/{exercise} | e1RM series, PRs |
| PUT | /admin/chaos | admin Cognito group only |

All authenticated routes use the Cognito authorizer. Errors are `application/problem+json`. Request validators + JSON Schema models apply to POST bodies. Stage throttling is 20 rps / burst 40, with lower limits on voice and form. CORS is limited to `https://app.tlecuyer.codes`. JSON access logs and X-Ray are on.
Implementation: **one `api` Lambda** with a tiny router (Powertools `APIGatewayRestResolver`) for all CRUD routes (fewer cold starts, one connection pool), plus separate `adapt`, `status`, and AI Lambdas.

---

## 6. Terraform design (modules first, resources only where needed)

```
infra/
  (state bucket)        # scripts/bootstrap_state.sh (CLI) → backend uses S3 + use_lockfile (TF ≥1.10), init with backend.hcl
  envs/prod/
    main.tf providers.tf variables.tf terraform.tfvars (gitignored) outputs.tf backend.tf
  modules/              # thin local wrappers that compose community modules
    network/  data/  auth/  api/  compute/  ai/  edge/  observability/  frontend/
```

| Area | Implementation | Why module vs resource |
|---|---|---|
| VPC, subnets, route tables | `terraform-aws-modules/vpc/aws` (no NAT, `enable_nat_gateway=false`) | module |
| VPC endpoints (lambda, ssm opt.) | `terraform-aws-modules/vpc/aws//modules/vpc-endpoints` | module |
| Security groups | `terraform-aws-modules/security-group/aws` (SG-to-SG rules) | module |
| RDS PostgreSQL | `terraform-aws-modules/rds/aws` (`create_monitoring_role=false`, `manage_master_user_password=true` → Secrets Manager) | module |
| RDS Proxy | `terraform-aws-modules/rds-proxy/aws` (`create_iam_role=false`, `role_arn=LabRole`) | module |
| ECR repos | `terraform-aws-modules/ecr/aws` | module |
| Lambdas (zip + image) | `terraform-aws-modules/lambda/aws` (`create_role=false`, `lambda_role=LabRole ARN`, `architectures=["arm64"]`; zip builds from `source_path`; images via its `docker-build` submodule or `scripts/push_image.sh`) | module |
| S3 site bucket + policy | Bucket shell created by `terraform_data` + `local-exec` (`aws s3api create-bucket`, idempotent); website config, policy (Cloudflare IPs), public-access block, encryption, ownership as raw `aws_s3_bucket_*` sub-resources | resource (must): Learner Lab SCP denies `s3:GetBucketObjectLockConfiguration`, which `aws_s3_bucket` and the s3-bucket module read on every refresh |
| ACM cert (api) | `terraform-aws-modules/acm/aws` (`create_route53_records=false`, validation via `cloudflare_dns_record`) | module |
| Cognito pool, client, domain, Google IdP, triggers | `lgallard/cognito-user-pool/aws` (fallback: raw `aws_cognito_*` if it fights LabRole) | module |
| SSM parameters | `terraform-aws-modules/ssm-parameter/aws` | module |
| SNS alarm topic | `terraform-aws-modules/sns/aws` | module |
| Alarms / metric filters | `terraform-aws-modules/cloudwatch/aws//modules/metric-alarm`, `log-metric-filter` | module |
| Warmer schedule | `terraform-aws-modules/eventbridge/aws` (`create_role=false`) | module |
| **API Gateway REST** (api, stage, deployment, authorizer, custom domain, base-path mapping, method settings, account log role) | **resources**: no maintained community module for REST v1 (`apigateway-v2` is HTTP/WebSocket only). Kept compact with the OpenAPI `body`. | resource (must) |
| CloudWatch dashboard | `aws_cloudwatch_dashboard` + `templatefile()` JSON | resource (no module) |
| Lambda permissions for API GW/Cognito | `allowed_triggers` in lambda module | module |
| Cloudflare: DNS records, zone settings, rulesets (WAF custom, rate limit, config rule SSL, cache rules, security headers, apex→app redirect), Turnstile widget | **Manual (you)**, following `docs/cloudflare-setup.md`. Terraform only *reads* Cloudflare IP ranges (`https://www.cloudflare.com/ips-v4` / `ips-v6` via an `http` data source) for the S3/API GW origin-lock policies. ACM validation CNAMEs are printed as Terraform outputs for you to paste in, and `aws_acm_certificate_validation` waits for them. | manual |
| Frontend upload + cache purge | `scripts/deploy_frontend.sh` (`aws s3 sync` + Cloudflare purge API), not Terraform (artifact deploy ≠ infra) | script |

**Learner Lab specifics**
- **Verified 2026-11-30:** the lab SCP denies `s3:GetBucketObjectLockConfiguration` (only that S3 read; all others work). `aws_s3_bucket` therefore can't be used, and buckets are created by CLI with config managed via sub-resources. Lambda concurrency limit is **1000** (not 10). LabRole **lacks `rds-db:connect`** → RDS Proxy uses secret (SCRAM) auth, and core Lambdas read the RDS-managed secret via a **Secrets Manager interface endpoint**. RDS Proxy itself works with LabRole. `LabRole` = `arn:aws:iam::970573944070:role/LabRole`.
- `data "aws_iam_role" "lab" { name = "LabRole" }` everywhere. Never create IAM. Modules that default to creating roles must have `create_role=false` / `create_iam_role=false`.
- Credentials: paste the Learner Lab "AWS Details" block into `~/.aws/credentials` at each session start. Terraform uses the default profile.
- Region `us-east-1`. Lambda concurrency may be capped at 10, so set reserved concurrency deliberately.
- Secrets (Gemini, Groq, Google OAuth secret, Turnstile secret, Cloudflare API token) go in `terraform.tfvars` (gitignored) → SSM SecureString / Cognito. Nothing in git.
- In Q&A: "Terraform declares the same primitives you see in the console; no PaaS, and I'll show each in the console."

---

## 7. One-week execution schedule

**Who does what.** **YOU** = needs your accounts or hands. **ME** = I write code/Terraform and run commands once you've given me credentials.

### Day 1 (Mon Nov 30): Foundations + risk spikes
- **YOU**
  - [ ] Add `tlecuyer.codes` to Cloudflare (free plan). If it's registered with **Route 53 Domains**: Route 53 → Registered domains → Edit name servers → Cloudflare's 2 NS. If it's registered at **name.com** (GitHub Student) with NS pointing to Route 53, change the NS at name.com instead. Disable DNSSEC first if it's on. Delete the old Route 53 hosted zone after Cloudflare shows "Active".
  - [ ] (Optional) Cloudflare API token with **Cache Purge** only, so `deploy_frontend.sh` can purge after deploys. Otherwise purge by hand.
  - [ ] Create the Turnstile widget for `app.tlecuyer.codes` and give me the site key (frontend) + secret key (goes to SSM via tfvars).
  - Days 2 and 5: work through `docs/cloudflare-setup.md` (DNS records from Terraform outputs, SSL/HSTS, cache rules, WAF + rate limit, security headers).
  - [ ] Get a Gemini API key (AI Studio) and a Groq API key.
  - [ ] Google Cloud console: OAuth client (Web). The redirect URI comes from me after the Cognito domain exists.
  - [ ] Start a Learner Lab session and paste credentials into `~/.aws/credentials`.
- **ME**
  - [ ] Repo scaffold (§10), `git init`, private GitHub repo (with your OK).
  - [ ] Terraform bootstrap (state bucket), `network`, `data` (RDS + Proxy). **Spike**: does RDS Proxy work with LabRole?
  - [ ] **Spike**: STT container (faster-whisper tiny/base vs Moonshine) on Lambda arm64 at 3 GB. Measure cold and warm latency on 5 clips.
  - [ ] **Spike**: fetch the HF Exercise-Correction squat model, convert to ONNX, run it on a golden clip.
- **Exit**: RDS reachable from a VPC Lambda, an STT number measured, HF squat stage model running via ONNX.

### Day 2 (Tue): Identity + API skeleton + frontend shell
- **ME**: `auth` (Cognito + Google + Turnstile triggers), `api` (OpenAPI REST, custom domain, ACM via Cloudflare), `api` Lambda with DB migrations + CRUD, `edge` (DNS records, SSL/HSTS, cache rules, origin lock), frontend scaffold (Vite + React + TS + Tailwind v4 + shadcn) with auth pages and app shell deployed to S3.
- **YOU**: paste the Cognito redirect URI into the Google OAuth client. Test sign-in on your phone.
- **Exit**: sign in (email + Google) at `https://app.tlecuyer.codes`, `GET /v1/me` works through Cloudflare, origins return 403 when hit directly.

### Day 3 (Wed): Core product loop
- **ME**: onboarding, Today, set logging, complete-workout + adapt rules + `llm-gateway` (Gemini/Groq, breaker, cache), history, progress chart, PR/streak badges. Unit tests for the adapt rules and parser.
- **Exit**: full manual loop: program → log sets → complete → plan changes with explanation.

### Day 4 (Thu): Voice + form check
- **ME**: voice (recorder UI, stt Lambda + Groq fallback, rules/LLM parser), form check for all four exercises (MediaPipe camera page, overlay, rep counter / plank hold timer, upload, `form-model` Lambda with one feature extractor per exercise, report UI, LLM cues). The server-side models + feature extractors for all four are built and golden-tested on Day 1–2, so Day 4 is mostly UI.
- **YOU**: record 2–3 clips per exercise (squat, lunge, plank, bicep curl), each with one good and one deliberately bad set (shallow squat, knee past toe, sagging/high plank, leaning-back curl), side and 45° views, and 20 voice phrases for testing. Real-world test at the gym if possible.
- **Exit**: both AI features work end-to-end on your phone.

### Day 5 (Fri): Observability + resilience (Wow Factor)
- **ME**: structured logs + correlation IDs, X-Ray, CloudWatch dashboard, alarms → SNS email, warmer, `/status` page, chaos switch + degraded-mode banners, k6 load test (RDS Proxy multiplexing, cold vs warm, throttle point), WAF rate-limit test script.
- **YOU**: confirm the SNS email subscription.
- **Exit**: dashboard full of real data. Chaos toggle flips providers and recovers.

### Day 6 (Sat): Polish + deck
- **ME**: UI polish pass, demo seed account (5 weeks of history), cost model (`docs/cost.md`), architecture + sequence diagrams, deck draft (§8), runbook with console-evidence screenshots, silent backup screen recording plan. 
- **YOU**: review the deck, start rehearsing.
- **Exit**: feature freeze, tag `v1.0-demo`.

### Day 7 (Sun): Rehearse
- **YOU**: ≥ 5 timed runs (target 9:30), record a silent backup video of the demo, AWS Cloud Practitioner practice questions.
- **ME**: fix only what rehearsal finds.
- **Morning of**: start the Learner Lab session, confirm RDS is running, `terraform apply -var demo_mode=true` (provisioned concurrency on), `scripts/warmup.sh`, open console tabs in demo order.

---

## 8. UI: simple, not "vibecoded"
- **Stack**: Vite + React + TypeScript + **Tailwind v4 + shadcn/ui** (components added via the shadcn CLI). Icons: `lucide-react`. Charts: **shadcn Charts** (Recharts). Forms: shadcn Form + react-hook-form + zod. Data: TanStack Query. Toasts: shadcn **Sonner**. No other component library and no hand-rolled widgets. Custom code is composition only.
- **Rules to avoid the generic AI look**: neutral `zinc` base with **one** accent color, no gradients, no glassmorphism, no emoji, no oversized hero sections or marketing copy inside the app. Real typography (Geist or Inter, tabular numerals for weights/reps). Consistent 4/8 px spacing. Dense, legible data tables like a real logger. Dark mode via shadcn theming. Copy is terse and specific ("Next: Squat 3×5 @ 235 lb"), not chirpy.
- **Layout (Arrow-inspired, web-adapted)**: phone-first with a bottom tab bar (`Today · History · Progress · Profile`) on small screens, and the shadcn **Sidebar** on desktop. Big thumb-reachable "Log set" and hold-to-talk buttons. Form check uses a full-screen camera view with a minimal HUD (rep count, depth bar).
- **Key components**: Card, Table, Tabs, Drawer (mobile sheets for the set editor / voice result), Dialog, Badge (PRs, streak), Progress, Chart, Skeleton, Alert (degraded-mode banner), Sonner, DropdownMenu, Avatar, Toggle Group (lb/kg), Form, Input, Button, Separator.

---

## 9. Requirement → evidence checklist (all shown in the 10 min)

| Requirement | Live proof | Console proof |
|---|---|---|
| S3 static hosting | app loads | bucket → Static website hosting + Cloudflare-IP policy; `curl` S3 URL → 403 |
| Custom domain via DNS | URL bar | Cloudflare DNS (proxied records) |
| CDN | `cf-cache-status: HIT` | Cloudflare cache rules + analytics |
| HTTPS-only + TLS | `http://` → 301 → `https://` | SSL/TLS Full (strict), Always HTTPS, HSTS, min TLS 1.2, ACM cert |
| DDoS L3/4 + L7 | — | Cloudflare DDoS overview + HTTP DDoS managed ruleset |
| WAF | rate-limit 429 from script | WAF managed rules, custom rules, Security Events |
| Turnstile | widget on sign-up | Turnstile analytics + CloudWatch log of a rejected token |
| Cognito email/pw + Google | both sign-ins | User Pool users, Google IdP, app client OAuth (PKCE) |
| API Gateway REST + Lambda | network tab `api.tlecuyer.codes/v1` | API GW resources, authorizer, custom domain, throttling, resource policy; Lambda list (zip + image) |
| RDS | data persists | RDS (not publicly accessible), Proxy, SGs, Performance Insights |
| External LLM | coaching cues, explanations | dashboard LLM panels per provider |
| Self-hosted models | form report, transcript | ECR repos, image Lambdas |
| Observability / resilience (wow) | chaos toggle → banner → recovery | dashboard, X-Ray map, alarm email |
| No PaaS | — | statement + Terraform module list on the architecture slide |

### 9.1 Deck outline (10 min)
1. Hook + problem (0:00–0:50). 2. Topology diagram (–1:30). 3. Form-check sequence diagram (–2:00). 4. Security layers (–2:30). 5. Algorithms: HF model + geometry + "algorithm decides, LLM explains" + STT latency numbers (–3:00). 6–7. **Live demo** (–6:30): http→https redirect, email + Turnstile sign-up, Google sign-in, voice log, live squat form check, complete workout → plan change, chaos toggle, `/status`. 8. Console evidence tour (–8:00). 9. Observability + load-test results (–8:40). 10. Retrospective: hurdles + root causes (Lambda↔RDS without NAT, STT cold starts, S3 website HTTPS, Learner Lab IAM, pickle→ONNX) (–9:20). 11. Viability, scaling bottlenecks, cost at 1k/10k/100k MAU, roadmap (–9:50). 12. Close.

Backup: silent screen recording of the demo (narrated live, as the rules require).
Q&A prep: cold starts, RDS pooling and Proxy pinning, REST vs HTTP API, NAT vs endpoints, S3 website vs CloudFront+OAC, PKCE, server-side Turnstile, ONNX vs pickle, STT model-size trade-off, why not GPU EC2 (cost), privacy (video stays on device), Terraform vs console.

---

## 10. Repository layout
```
Final/
  PLAN.md  README.md  .gitignore
  infra/ (bootstrap, envs/prod, modules/*, api/openapi.yaml.tftpl, dashboards/*.json.tftpl)
  frontend/ (Vite + shadcn; src/{app,routes,components/ui,features/{auth,workout,voice,form,progress,status},lib})
  services/
    core/{api,adapt,status,migrate,shared}/        # Python 3.12 zip
    cognito_triggers/{pre_signup,pre_auth,post_confirmation}/
    ai/llm_gateway/  ai/stt/Dockerfile  ai/form_model/Dockerfile
  ml/ (vendor/fetch.sh, convert.py, FEATURES.md, golden/)
  db/migrations/
  prompts/ (form_cues.v1.md, program_change.v1.md, voice_parse.v1.md)
  scripts/ (deploy_frontend.sh, push_image.sh, warmup.sh, smoke_test.sh, chaos.sh, load_test.js)
  docs/ (runbook.md, cost.md, architecture/, decisions/)
  tests/
```

---

## 11. Risks and fallbacks
| Risk | Fallback |
|---|---|
| RDS Proxy blocked in Learner Lab | Connection reuse + reserved concurrency. Present Proxy as the production design. |
| STT too slow even warm | Make Groq Whisper primary, with the self-hosted model as the secondary (still demoed and timed). |
| HF features don't map cleanly to browser MediaPipe | Use only the squat stage model + our geometry rules (depth/tempo/knee/feet ratios), and say so honestly. |
| `lgallard` Cognito module fights LabRole / triggers | Raw `aws_cognito_*` resources (≈ 6 resources). |
| Lambda container images too slow to cold start | Warmer + provisioned concurrency in the demo window. Slim images (no torch). |
| Gemini credits gone | Flip SSM provider order to Groq-first. |
| Camera fails live | Pre-recorded clip run through the same in-browser pipeline, narrated live. |
| Cloudflare NS propagation slow | Do it **today**. Propagation is usually < 1 h, worst case 24–48 h. |
| Budget | Stop RDS when idle. Provisioned concurrency only in `demo_mode`. `terraform destroy` after grading. |

---

## 12. Still to confirm
- Exact presentation date/time (schedule assumes Mon Dec 7).
- Is `tlecuyer.codes` registered **in Route 53 Domains** or at another registrar with Route 53 hosting the DNS? (This decides where you change the nameservers.)
- OK to create a **private GitHub repo** for this project?
