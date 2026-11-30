"""Postgres access for in-VPC Lambdas via RDS Proxy.

- Auth: the RDS-managed master secret is read from Secrets Manager (through the
  Secrets Manager VPC interface endpoint) once per execution environment and used for
  SCRAM-SHA-256 to the Proxy. No password in code, env vars, or Terraform state.
  (IAM DB auth would be preferred, but Learner Lab's LabRole lacks rds-db:connect.)
- TLS: required by the Proxy; its cert chains to Amazon Trust Services, so the default
  system trust store verifies it.
- One connection per warm execution environment, reused across invocations; the Proxy
  multiplexes these onto a small pool of real DB connections.
"""

from __future__ import annotations

import json
import os
import ssl
from typing import Any

import boto3
import pg8000.native

_HOST = os.environ["DB_PROXY_HOST"]
_PORT = int(os.environ.get("DB_PORT", "5432"))
_NAME = os.environ["DB_NAME"]
_SECRET_ARN = os.environ["DB_SECRET_ARN"]
_REGION = os.environ.get("AWS_REGION", "us-east-1")

_secrets = boto3.client("secretsmanager", region_name=_REGION)
_ssl_ctx = ssl.create_default_context()
_creds: dict[str, str] | None = None
_conn: pg8000.native.Connection | None = None


def _credentials(refresh: bool = False) -> dict[str, str]:
    global _creds
    if _creds is None or refresh:
        _creds = json.loads(_secrets.get_secret_value(SecretId=_SECRET_ARN)["SecretString"])
    return _creds


def _connect(refresh_secret: bool = False) -> pg8000.native.Connection:
    creds = _credentials(refresh_secret)
    return pg8000.native.Connection(
        user=creds["username"],
        password=creds["password"],
        host=_HOST,
        port=_PORT,
        database=_NAME,
        ssl_context=_ssl_ctx,
        timeout=10,
        application_name=os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "formcoach"),
    )


def conn() -> pg8000.native.Connection:
    """Return the cached connection, reconnecting if it was dropped (e.g. Proxy idle timeout)."""
    global _conn
    if _conn is not None:
        try:
            _conn.run("SELECT 1")
            return _conn
        except Exception:
            try:
                _conn.close()
            except Exception:
                pass
            _conn = None
    try:
        _conn = _connect()
    except pg8000.native.DatabaseError as e:
        # 28P01 = auth failure: the secret may have rotated since cold start — refetch once.
        if "28P01" not in str(e):
            raise
        _conn = _connect(refresh_secret=True)
    return _conn


def query(sql: str, **params: Any) -> list[dict[str, Any]]:
    """Run a statement and return rows as dicts."""
    c = conn()
    rows = c.run(sql, **params)
    if not c.columns:
        return []
    cols = [col["name"] for col in c.columns]
    return [dict(zip(cols, row)) for row in rows or []]
