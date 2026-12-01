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


## Phase D — Hardening (Day 5)
_WAF custom rules, rate limiting, cache rules, security headers, HSTS, apex/www → app redirect rule._
