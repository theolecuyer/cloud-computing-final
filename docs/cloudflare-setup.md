# Cloudflare setup (manual) — tlecuyer.codes

Done by hand in the Cloudflare dashboard. Every step here is also demo evidence — know where each screen is.

## Phase A — Zone onboarding ✅ (2026-11-30)
- [x] Zone `tlecuyer.codes` added on the Free plan
- [x] Placeholder records: `A @ 192.0.2.1` (proxied), `A www 192.0.2.1` (proxied)
- [x] DNSSEC confirmed off at name.com
- [x] name.com nameservers switched to Cloudflare
- [x] Zone **Active** (2026-11-30)
- [ ] **Delete the Route 53 hosted zone** for tlecuyer.codes (no longer authoritative)

## Phase B — Safe settings (REMINDER: not done yet)
- [x] SSL/TLS → Overview → mode **Full (strict)**
- [x] SSL/TLS → Edge Certificates → **Always Use HTTPS** on
- [x] Edge Certificates → **Minimum TLS Version 1.2**
- [x] Edge Certificates → **TLS 1.3** on
- [x] Edge Certificates → **Automatic HTTPS Rewrites** on
- [ ] Security → Bots → **Bot Fight Mode** on
- [ ] Security → WAF → Managed rules → confirm the free managed ruleset is enabled
- [x] Turnstile → Add widget `FormCoach`, hostnames `app.tlecuyer.codes` + `localhost`, mode **Managed** → put site key + secret key into `infra/envs/prod/terraform.tfvars` (never in chat or git)
- [ ] HSTS — **leave OFF until Phase D**

## Phase C — Origin records (Day 2; values from `terraform output api` / `terraform output frontend`)
DNS → Records → Add record:

| # | Type | Name | Target | Proxy | Why |
|---|---|---|---|---|---|
| C1 | CNAME | `_4fdaab4fd58b661c1b94c124f2587e44.api` | `_9ca9bee12245258f6fde92dd949b1af9.wzccmgtwzk.acm-validations.aws` | **DNS only (grey)** | Proves domain ownership to AWS so ACM issues the `api.tlecuyer.codes` certificate. Must stay grey + stay in place (renewals). |
| C2 | CNAME | `app` | `app.tlecuyer.codes.s3-website-us-east-1.amazonaws.com` | **Proxied (orange)** | Frontend. The bucket only accepts Cloudflare IPs. |
| C3 | CNAME | `api` | `d-wkxxymnosb.execute-api.us-east-1.amazonaws.com` | **Proxied (orange)** | API custom domain. |

- [x] C1 added → cert ISSUED (2026-11-30)
- [x] C2 added — https://app.tlecuyer.codes → 200 via Cloudflare; raw S3 website URL → 403
- [x] **Configuration Rule for the S3 origin** (Rules → Overview → Create rule → Configuration Rule):
  name `app-origin-ssl`, *When* Hostname equals `app.tlecuyer.codes`, *Then* **SSL = Flexible**.
  Why: S3 website endpoints only speak HTTP. Browser↔Cloudflare stays HTTPS; Cloudflare↔S3 is HTTP, and S3 only accepts Cloudflare's IPs. Every other hostname (incl. `api`) keeps **Full (strict)**.
- [ ] **C4 — SPA deep links (URL Rewrite Rule)** (Rules → Overview → Create rule → **URL Rewrite Rule**):
  name `spa-fallback`; *When* custom expression:
  `(http.host eq "app.tlecuyer.codes" and not starts_with(http.request.uri.path, "/assets/") and not http.request.uri.path in {"/favicon.svg" "/icons.svg"})`
  *Then* Path → **Rewrite to… Static** `/index.html` (Query: Preserve).
  Why: S3 website hosting serves the SPA shell for `/history` etc. as its *error document* → HTTP **404** (renders fine, but wrong status, not cacheable, noisy in logs). The rewrite makes Cloudflare fetch `/index.html` from S3 for app routes → **200**.
- [x] C3 added — https://api.tlecuyer.codes/v1/health → 200 via Cloudflare; then `lock_api_to_cloudflare = true`


## Phase D — Hardening (Day 5). Do them in this order; test the app after each.

### D1. Security rules → WAF → Custom rules (Free plan: up to 5)
| Name | Expression (Edit expression) | Action |
|---|---|---|
| `block-scanners` | `(http.request.uri.path contains "/.env") or (http.request.uri.path contains "wp-") or (http.request.uri.path contains ".php") or (http.request.uri.path contains "/.git")` | Block |
| `app-read-only` | `(http.host eq "app.tlecuyer.codes" and not http.request.method in {"GET" "HEAD"})` | Block |
| `api-requires-auth` | `(http.host eq "api.tlecuyer.codes" and http.request.method ne "OPTIONS" and not http.request.uri.path in {"/v1/health"} and not any(http.request.headers.names[*] eq "authorization"))` | Block |
Evidence for the demo: Security → **Events** shows the blocks (the `/v1/.env` scanner we already saw would now be stopped at the edge instead of reaching AWS).

### D2. Security rules → **Rate limiting rules** (Free plan: 1 rule, 10 s window)
- Name `ai-endpoints`, *If*: `(http.host eq "api.tlecuyer.codes" and (starts_with(http.request.uri.path, "/v1/voice-logs") or starts_with(http.request.uri.path, "/v1/form-analyses")))`
- Characteristics: IP · Period **10 s** · Requests **15** · Action **Block** for **10 s**.
- Why: the AI endpoints are the expensive ones (Lambda containers + paid LLM tokens). Demo: `scripts/` loop of 20 quick requests → 429 from Cloudflare.

### D3. Caching → Cache Rules
| Name | When | Then |
|---|---|---|
| `spa-assets` | Hostname eq `app.tlecuyer.codes` and URI path starts with `/assets/` | Eligible for cache · Edge TTL: respect origin (1 year, immutable) |
| `mediapipe` | Hostname eq `app.tlecuyer.codes` and URI path starts with `/mediapipe/` | Eligible for cache · Edge TTL 1 day (`.wasm` isn't cached by default) |
| `api-bypass` | Hostname eq `api.tlecuyer.codes` | Bypass cache |
Check: `curl -sI https://app.tlecuyer.codes/mediapipe/vision_wasm_internal.wasm | grep cf-cache-status` → `HIT` on the 2nd request.

### D4. Rules → Transform Rules → **Modify Response Header** (`app-security-headers`, Hostname eq `app.tlecuyer.codes`) — Set static:
- `X-Content-Type-Options: nosniff`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `X-Frame-Options: DENY`
- `Permissions-Policy: camera=(self), microphone=(self), geolocation=(), payment=()`
- First as **`Content-Security-Policy-Report-Only`** (open the app, use sign-in, voice and form check, check the console for violations), then rename the header to **`Content-Security-Policy`**:
  `default-src 'self'; script-src 'self' 'wasm-unsafe-eval' https://challenges.cloudflare.com https://static.cloudflareinsights.com; connect-src 'self' https://api.tlecuyer.codes https://cognito-idp.us-east-1.amazonaws.com https://formcoach-tlecuyer.auth.us-east-1.amazoncognito.com https://storage.googleapis.com https://cloudflareinsights.com; frame-src https://challenges.cloudflare.com; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; worker-src 'self' blob:; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`

### D5. SSL/TLS → Edge Certificates → **HSTS** (only once everything above works)
- Enable, max-age **6 months**, include subdomains **on**, preload **off**, No-Sniff **on**.

### D6. Rules → **Redirect Rules** → Single redirect `apex-to-app`
- When: Hostname is in `{"tlecuyer.codes" "www.tlecuyer.codes"}` → Static URL `https://app.tlecuyer.codes`, **301**, preserve query string.

### D7. (from Phase C) URL Rewrite Rule `spa-fallback` (see C4) — deep links return 200.

### Still open from Phase B
- [ ] Security → Bots → **Bot Fight Mode** on
- [ ] Confirm the free **WAF managed ruleset** is enabled
