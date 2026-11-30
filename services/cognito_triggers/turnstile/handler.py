"""Cognito Pre sign-up + Pre authentication trigger: server-side Cloudflare Turnstile check.

The SPA renders the Turnstile widget and sends its one-time token with the Cognito call:
  SignUp(..., ClientMetadata={"turnstileToken": t})          → PreSignUp_SignUp
  InitiateAuth(..., ClientMetadata={"turnstileToken": t})    → PreAuthentication_Authentication
We verify the token with Cloudflare's siteverify API using the secret key. Any failure
raises, which makes Cognito reject the sign-up / sign-in — so bots calling the Cognito API
directly (bypassing the page) are blocked too.

Federated sign-ins (Google) skip this: Google's own login page provides bot protection and
the redirect flow carries no Turnstile token.

Runs OUTSIDE the VPC (needs internet to reach challenges.cloudflare.com). stdlib only.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request

log = logging.getLogger()
log.setLevel(logging.INFO)

SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
SECRET = os.environ["TURNSTILE_SECRET_KEY"]
EXPECTED_HOSTNAMES = set(filter(None, os.environ.get("TURNSTILE_HOSTNAMES", "").split(",")))

# Trigger sources that carry a Turnstile token from our own forms.
CHECKED_SOURCES = {"PreSignUp_SignUp", "PreAuthentication_Authentication"}


class TurnstileRejected(Exception):
    """Raised to make Cognito fail the request. Message is shown to the client."""


def verify(token: str, remote_ip: str | None) -> dict:
    data = {"secret": SECRET, "response": token}
    if remote_ip:
        data["remoteip"] = remote_ip
    req = urllib.request.Request(SITEVERIFY, data=urllib.parse.urlencode(data).encode(), method="POST")
    with urllib.request.urlopen(req, timeout=4) as r:
        return json.loads(r.read())


def handler(event, _context):
    source = event.get("triggerSource", "")
    username = event.get("userName", "")

    if source not in CHECKED_SOURCES:
        log.info(json.dumps({"turnstile": "skipped", "source": source}))
        if source == "PreSignUp_ExternalProvider":
            # Federated users have a verified email from the IdP.
            event["response"]["autoVerifyEmail"] = True
        return event

    meta = event["request"].get("clientMetadata") or {}
    validation = event["request"].get("validationData") or {}
    token = meta.get("turnstileToken") or validation.get("turnstileToken")
    remote_ip = (event["request"].get("userContextData") or {}).get("sourceIp")

    if not token:
        log.warning(json.dumps({"turnstile": "rejected", "reason": "missing-token", "source": source, "user": username}))
        raise TurnstileRejected("Bot check required. Please complete the verification and try again.")

    try:
        result = verify(token, remote_ip)
    except Exception as e:  # Cloudflare unreachable → fail closed
        log.error(json.dumps({"turnstile": "error", "error": str(e), "source": source}))
        raise TurnstileRejected("Bot check unavailable. Please try again.") from e

    ok = bool(result.get("success"))
    if ok and EXPECTED_HOSTNAMES and result.get("hostname") not in EXPECTED_HOSTNAMES:
        ok = False
        result.setdefault("error-codes", []).append("unexpected-hostname")

    log.info(json.dumps({
        "turnstile": "passed" if ok else "rejected",
        "source": source,
        "user": username,
        "hostname": result.get("hostname"),
        "errors": result.get("error-codes", []),
    }))
    if not ok:
        raise TurnstileRejected("Bot check failed. Please refresh and try again.")
    return event
