"""LLM gateway: one place that talks to external LLM APIs (runs OUTSIDE the VPC).

Invoked by core Lambdas (through the Lambda VPC endpoint) with structured CONTEXT only:
    {"task": "program_change" | "form_cues" | "voice_parse", "context": {...}, "chaos": {...}}
Returns:
    {"ok", "text", "json", "provider", "model", "latency_ms", "fallback_used", "attempts": [...]}

Resilience:
  - provider chain (default gemini → groq), each with a hard timeout (LLM_TIMEOUT_S)
  - per-provider circuit breaker (open after 3 failures in 60 s, half-open after 30 s)
  - "chaos" switches injected by the caller simulate an outage for the live demo
  - if every provider fails, ok=false and the caller uses its deterministic fallback text
Observability: CloudWatch Embedded Metric Format lines (LLMLatency / LLMError / LLMFallback).
Stateless on purpose: caching + ai_calls logging live in the core tier, which has the DB.
Stdlib only (urllib) → tiny zip, fast cold start.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

import boto3

PROVIDERS = [p.strip() for p in os.environ.get("LLM_PROVIDERS", "gemini,groq").split(",") if p.strip()]
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", "4"))
PARAMS = {"gemini": os.environ.get("GEMINI_KEY_PARAM", ""), "groq": os.environ.get("GROQ_KEY_PARAM", "")}

BREAKER_FAILS, BREAKER_WINDOW_S, BREAKER_COOLDOWN_S = 3, 60, 30
_breaker: dict[str, dict] = {}
_keys: dict[str, str] | None = None


# ----------------------------------------------------------------- prompts (grounded)

GROUNDING = (
    "Use ONLY the facts in CONTEXT. Never invent numbers, weights, exercises, injuries or advice that "
    "CONTEXT does not support. Quote weights exactly as written in CONTEXT, with their units. "
    "Plain text only: no markdown, no bullet points, no emojis."
)

TASKS = {
    "program_change": {
        "system": (
            "You are FormCoach, a concise, encouraging strength coach. CONTEXT lists what the lifter did in "
            "today's session and the rule the program applied to each lift. Explain why each lift's weight "
            "changed or stayed the same, one short sentence per lift, in the order given, skipping lifts "
            f"whose rule is not_performed. At most 70 words in total. {GROUNDING}"
        ),
        "max_tokens": 220,
    },
    "form_cues": {
        "system": (
            "You are FormCoach, a concise strength coach reviewing a set analysed by a pose model. CONTEXT has "
            "per-rep measurements and model labels. Give the 2 or 3 most important, actionable cues, most "
            "important first, each one sentence starting with an imperative verb, then one sentence on what "
            f"went well if CONTEXT supports it. At most 80 words. {GROUNDING}"
        ),
        "max_tokens": 260,
    },
    "voice_parse": {
        "system": (
            "Convert a lifter's spoken set log into JSON. CONTEXT has the transcript and the allowed exercise "
            "slugs. Return exactly one JSON object with keys exercise (one of the allowed slugs or null), "
            "load (number or null), unit ('lb', 'kg' or null), reps (integer or null), rpe (number 1-10 or "
            "null), confidence (0-1). Use null for anything not said. Output only the JSON object."
        ),
        "max_tokens": 120,
        "json": True,
    },
}


# ----------------------------------------------------------------- providers

def _keys_from_ssm() -> dict[str, str]:
    global _keys
    if _keys is None:
        names = [n for n in PARAMS.values() if n]
        found = {}
        if names:
            r = boto3.client("ssm").get_parameters(Names=names, WithDecryption=True)
            found = {p["Name"]: p["Value"] for p in r["Parameters"]}
        _keys = {prov: found.get(name, "") for prov, name in PARAMS.items()}
    return _keys


def _post(url: str, headers: dict, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise RuntimeError(f"HTTP {e.code}: {detail}") from None


def _gemini(key: str, system: str, user: str, max_tokens: int, want_json: bool, timeout: float) -> tuple[str, int, int]:
    cfg: dict = {"maxOutputTokens": max_tokens, "temperature": 0.3}
    if want_json:
        cfg["responseMimeType"] = "application/json"
    out = _post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
        {"x-goog-api-key": key},
        {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": cfg},
        timeout,
    )
    parts = out["candidates"][0]["content"].get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    u = out.get("usageMetadata", {})
    return text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)


def _groq(key: str, system: str, user: str, max_tokens: int, want_json: bool, timeout: float) -> tuple[str, int, int]:
    body: dict = {
        "model": GROQ_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.3,
        "max_tokens": max_tokens,
    }
    if want_json:
        body["response_format"] = {"type": "json_object"}
    out = _post("https://api.groq.com/openai/v1/chat/completions", {"Authorization": f"Bearer {key}"}, body, timeout)
    u = out.get("usage", {})
    return out["choices"][0]["message"]["content"].strip(), u.get("prompt_tokens", 0), u.get("completion_tokens", 0)


CALLERS = {"gemini": (_gemini, lambda: GEMINI_MODEL), "groq": (_groq, lambda: GROQ_MODEL)}


# ----------------------------------------------------------------- circuit breaker + metrics

def _breaker_open(provider: str) -> bool:
    b = _breaker.get(provider)
    return bool(b and b.get("open_until", 0) > time.time())


def _record(provider: str, ok: bool) -> None:
    b = _breaker.setdefault(provider, {"fails": []})
    now = time.time()
    if ok:
        b["fails"], b["open_until"] = [], 0
        return
    b["fails"] = [t for t in b["fails"] if now - t < BREAKER_WINDOW_S] + [now]
    if len(b["fails"]) >= BREAKER_FAILS:
        b["open_until"] = now + BREAKER_COOLDOWN_S


def _emf(task: str, provider: str, latency_ms: float, ok: bool, fallback: bool) -> None:
    print(json.dumps({
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [{
                "Namespace": "FormCoach",
                "Dimensions": [["Provider"], ["Task"]],
                "Metrics": [{"Name": "LLMLatency", "Unit": "Milliseconds"}, {"Name": "LLMError", "Unit": "Count"},
                            {"Name": "LLMFallback", "Unit": "Count"}, {"Name": "LLMSuccess", "Unit": "Count"}],
            }],
        },
        "Provider": provider, "Task": task,
        "LLMLatency": round(latency_ms), "LLMError": 0 if ok else 1, "LLMFallback": 1 if fallback else 0, "LLMSuccess": 1 if ok else 0,
    }))


# ----------------------------------------------------------------- handler

def handler(event, _context):
    task = event.get("task")
    spec = TASKS.get(task)
    if not spec:
        return {"ok": False, "error": f"unknown task {task!r}"}
    chaos = event.get("chaos") or {}
    user = "CONTEXT:\n" + json.dumps(event.get("context", {}), ensure_ascii=False, indent=1)
    keys = _keys_from_ssm()
    attempts = []

    for i, provider in enumerate(PROVIDERS):
        call, model = CALLERS[provider]
        t0 = time.perf_counter()
        attempt = {"provider": provider, "model": model()}
        try:
            if chaos.get(provider) == "down":
                raise RuntimeError("chaos: provider forced down")
            if not keys.get(provider):
                raise RuntimeError("no API key configured")
            if _breaker_open(provider):
                raise RuntimeError("circuit open")
            text, tin, tout = call(keys[provider], spec["system"], user, spec["max_tokens"], spec.get("json", False), TIMEOUT_S)
            if not text:
                raise RuntimeError("empty response")
            parsed = None
            if spec.get("json"):
                parsed = json.loads(text.strip().removeprefix("```json").removesuffix("```").strip())
            latency = (time.perf_counter() - t0) * 1000
            _record(provider, True)
            _emf(task, provider, latency, True, i > 0)
            attempts.append(attempt | {"ok": True, "latency_ms": round(latency)})
            return {
                "ok": True, "text": text, "json": parsed, "provider": provider, "model": model(),
                "latency_ms": round(latency), "tokens_in": tin, "tokens_out": tout,
                "fallback_used": i > 0, "attempts": attempts,
            }
        except Exception as e:  # noqa: BLE001 — any failure → next provider
            latency = (time.perf_counter() - t0) * 1000
            skipped = str(e) in ("circuit open", "no API key configured")
            if not skipped and not str(e).startswith("chaos"):
                _record(provider, False)
            _emf(task, provider, latency, False, i > 0)
            attempts.append(attempt | {"ok": False, "latency_ms": round(latency), "error": str(e)[:200]})
            print(json.dumps({"level": "WARNING", "llm_attempt_failed": provider, "task": task, "error": str(e)[:300]}))

    return {"ok": False, "provider": None, "fallback_used": True, "attempts": attempts}
