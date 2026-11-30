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
- [ ] SSL/TLS → Overview → mode **Full (strict)**
- [ ] SSL/TLS → Edge Certificates → **Always Use HTTPS** on
- [ ] Edge Certificates → **Minimum TLS Version 1.2**
- [ ] Edge Certificates → **TLS 1.3** on
- [ ] Edge Certificates → **Automatic HTTPS Rewrites** on
- [ ] Security → Bots → **Bot Fight Mode** on
- [ ] Security → WAF → Managed rules → confirm the free managed ruleset is enabled
- [ ] Turnstile → Add widget `FormCoach`, hostnames `app.tlecuyer.codes` + `localhost`, mode **Managed** → put site key + secret key into `infra/envs/prod/terraform.tfvars` (never in chat or git)
- [ ] HSTS — **leave OFF until Phase D**

## Phase C — Origin records (Day 2, values come from `terraform output`)
_Filled in once Terraform has created S3 / API Gateway / ACM._

## Phase D — Hardening (Day 5)
_WAF custom rules, rate limiting, cache rules, security headers, HSTS, apex/www → app redirect rule._
