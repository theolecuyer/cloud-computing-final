"""Core-tier client for the LLM gateway Lambda.

Core Lambdas are in a VPC with no internet route, so they reach the (out-of-VPC) gateway
through the Lambda interface VPC endpoint. This module also owns the parts that need the
database: a 7-day response cache (llm_cache) and an audit/cost log of every attempt (ai_calls).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any

import boto3
from botocore.config import Config

from shared import db

log = logging.getLogger()

# Pooled HTTPS connections to the Lambda VPC endpoint go stale after ~350 s idle (the endpoint drops
# them silently). With retries disabled, the first call after a quiet period failed with
# "SSL: UNEXPECTED_EOF_WHILE_READING". Standard mode retries connection-level errors (and throttles)
# with backoff; keep-alive reduces how often it happens.
_lambda = boto3.client(
    "lambda",
    config=Config(read_timeout=14, connect_timeout=2, tcp_keepalive=True, retries={"mode": "standard", "max_attempts": 3}),
)
_FUNCTION = os.environ.get("LLM_GATEWAY_FUNCTION", "formcoach-llm-gateway")


def _hash(task: str, context: dict) -> str:
    return hashlib.sha256(f"{task}|{json.dumps(context, sort_keys=True)}".encode()).hexdigest()


def chaos_settings() -> dict[str, str]:
    rows = db.query("SELECT value FROM app_settings WHERE key = 'chaos'")
    return rows[0]["value"] if rows else {}


def generate(task: str, context: dict, user_id: str | None = None, use_cache: bool = True) -> dict[str, Any]:
    key = _hash(task, context)
    if use_cache:
        hit = db.query(
            "SELECT response FROM llm_cache WHERE prompt_hash = :k AND created_at > now() - interval '7 days'", k=key
        )
        if hit:
            return {**hit[0]["response"], "cached": True}

    try:
        chaos = chaos_settings()
    except Exception:  # settings table missing/unreachable must never block coaching text
        chaos = {}

    try:
        raw = _lambda.invoke(
            FunctionName=_FUNCTION,
            Payload=json.dumps({"task": task, "context": context, "chaos": chaos}).encode(),
        )["Payload"].read()
        result = json.loads(raw)
    except Exception as e:  # gateway unreachable → caller falls back to deterministic text
        log.warning("llm gateway invoke failed: %s", e)
        result = {"ok": False, "attempts": [{"provider": "gateway", "ok": False, "error": str(e)[:200]}]}

    for a in result.get("attempts", []):
        try:
            db.query(
                """INSERT INTO ai_calls (user_id, kind, provider, model, latency_ms, tokens_in, tokens_out, ok, error)
                   VALUES (CAST(:u AS uuid), :k, :p, :m, :l, :ti, :to, :ok, :err)""",
                u=user_id, k=task, p=a.get("provider", "?"), m=a.get("model"), l=a.get("latency_ms"),
                ti=result.get("tokens_in") if a.get("ok") else None, to=result.get("tokens_out") if a.get("ok") else None,
                ok=bool(a.get("ok")), err=a.get("error"),
            )
        except Exception:
            log.exception("ai_calls insert failed")

    if result.get("ok") and use_cache:
        cacheable = {k: result.get(k) for k in ("text", "json", "provider", "model")}
        db.query(
            """INSERT INTO llm_cache (prompt_hash, response) VALUES (:k, CAST(:r AS jsonb))
               ON CONFLICT (prompt_hash) DO UPDATE SET response = EXCLUDED.response, created_at = now()""",
            k=key, r=json.dumps(cacheable),
        )
    return {**result, "cached": False}


def transcribe(audio_b64: str, mime: str, user_id: str | None = None) -> dict[str, Any]:
    """Hedged speech-to-text through the gateway (self-hosted Whisper → Groq). No caching."""
    try:
        chaos = chaos_settings()
    except Exception:
        chaos = {}
    try:
        raw = _lambda.invoke(
            FunctionName=_FUNCTION,
            Payload=json.dumps({"task": "transcribe", "audio_b64": audio_b64, "mime": mime, "chaos": chaos}).encode(),
        )["Payload"].read()
        result = json.loads(raw)
    except Exception as e:
        log.warning("transcribe invoke failed: %s", e)
        result = {"ok": False, "attempts": [{"provider": "gateway", "ok": False, "error": str(e)[:200]}]}
    for a in result.get("attempts", []):
        try:
            db.query(
                """INSERT INTO ai_calls (user_id, kind, provider, model, latency_ms, ok, error)
                   VALUES (CAST(:u AS uuid), 'stt', :p, :m, :l, :ok, :err)""",
                u=user_id, p=a.get("provider", "?"), m=result.get("model") if a.get("ok") else None,
                l=a.get("latency_ms"), ok=bool(a.get("ok")), err=a.get("error"),
            )
        except Exception:
            log.exception("ai_calls insert failed")
    return result


_FORM_FUNCTION = os.environ.get("FORM_MODEL_FUNCTION", "formcoach-form-model")


class ModelUnavailable(Exception):
    """The self-hosted model couldn't be reached (after retries)."""


def analyze_form(exercise: str, fps: float, frames: list) -> dict[str, Any]:
    """Self-hosted form model (ONNX container) via the Lambda VPC endpoint."""
    try:
        raw = _lambda.invoke(
            FunctionName=_FORM_FUNCTION,
            Payload=json.dumps({"exercise": exercise, "fps": fps, "frames": frames}).encode(),
        )["Payload"].read()
    except Exception as e:
        log.warning("form model invoke failed: %s", e)
        raise ModelUnavailable(str(e)) from e
    return json.loads(raw)


def invoke_json(function: str, payload: dict) -> dict[str, Any]:
    """Generic synchronous invoke used by health checks (raises on transport errors)."""
    raw = _lambda.invoke(FunctionName=function, Payload=json.dumps(payload).encode())["Payload"].read()
    return json.loads(raw)


GATEWAY_FUNCTION = _FUNCTION
FORM_FUNCTION = _FORM_FUNCTION
STT_FUNCTION = os.environ.get("STT_FUNCTION", "formcoach-stt")
