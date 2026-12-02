"""FormCoach REST API (core, in-VPC). One Lambda behind API Gateway REST API resources.

API Gateway does per-resource/method routing + Cognito JWT validation; this function
re-dispatches with Powertools' resolver and talks to Postgres via RDS Proxy.
Every query is scoped to the caller's user id (derived from the verified Cognito `sub`).
Weights are stored and returned in lb; the client converts for display.
"""

from __future__ import annotations

import os
from typing import Any

from aws_lambda_powertools import Logger, Metrics
from aws_lambda_powertools.event_handler import APIGatewayRestResolver, CORSConfig, Response
from aws_lambda_powertools.event_handler.exceptions import (
    BadRequestError,
    NotFoundError,
)
from aws_lambda_powertools.metrics import MetricUnit

from adapt import RULE_LABELS, FormSummary, LoggedSet, Prescription, decide, e1rm, fallback_explanation
from adapt import _fmt as format_weight
from shared import db, llm
from shared.serialize import dumps, is_uuid

logger = Logger(service="api")
metrics = Metrics(namespace="FormCoach", service="api")

cors = CORSConfig(
    allow_origin=os.environ.get("CORS_ORIGIN", "https://app.tlecuyer.codes"),
    extra_origins=[o for o in os.environ.get("CORS_EXTRA_ORIGINS", "").split(",") if o],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-Id"],
    max_age=600,
)
app = APIGatewayRestResolver(cors=cors, serializer=dumps, strip_prefixes=["/v1"])


# ---------------------------------------------------------------- helpers

class ConflictError(Exception):
    pass


def problem(status: int, title: str, detail: str) -> Response:
    return Response(
        status_code=status,
        content_type="application/problem+json",
        body=dumps({"type": "about:blank", "title": title, "status": status, "detail": detail}),
    )


@app.exception_handler(BadRequestError)
def _bad_request(e: BadRequestError):
    return problem(400, "Bad Request", str(e))


@app.exception_handler(NotFoundError)
def _not_found(e: NotFoundError):
    return problem(404, "Not Found", str(e))


@app.exception_handler(ConflictError)
def _conflict(e: ConflictError):
    return problem(409, "Conflict", str(e))


@app.exception_handler(llm.ModelUnavailable)
def _model_unavailable(e: Exception):
    metrics.add_metric(name="ModelUnavailable", unit=MetricUnit.Count, value=1)
    return problem(503, "Service Unavailable", "Form analysis is temporarily unavailable. Please try again in a moment.")


@app.exception_handler(Exception)
def _unhandled(e: Exception):
    logger.exception("unhandled error")
    metrics.add_metric(name="UnhandledError", unit=MetricUnit.Count, value=1)
    return problem(500, "Internal Server Error", "Something went wrong. Please try again.")


def claims() -> dict[str, Any]:
    return (app.current_event.request_context.authorizer.raw_event or {}).get("claims", {})


def current_user() -> dict[str, Any]:
    """Lazily upsert the users row from verified Cognito claims (no post-confirmation trigger needed)."""
    c = claims()
    sub = c.get("sub")
    if not sub:
        raise BadRequestError("missing identity")
    rows = db.query(
        """
        INSERT INTO users (cognito_sub, email, display_name)
        VALUES (:sub, :email, :name)
        ON CONFLICT (cognito_sub) DO UPDATE SET email = EXCLUDED.email
        RETURNING id, email, display_name, unit_pref, created_at
        """,
        sub=sub, email=c.get("email", ""), name=c.get("name") or None,
    )
    user = rows[0]
    logger.append_keys(user_id=str(user["id"]))
    return user


def body() -> dict[str, Any]:
    b = app.current_event.json_body
    if not isinstance(b, dict):
        raise BadRequestError("JSON object body required")
    return b


def idem_key() -> str | None:
    return app.current_event.get_header_value("Idempotency-Key", case_sensitive=False)


def require_uuid(value: str, what: str) -> str:
    if not is_uuid(value):
        raise NotFoundError(f"{what} not found")
    return value


def exercise_id(slug: str) -> int:
    rows = db.query("SELECT id FROM exercises WHERE slug = :s", s=slug)
    if not rows:
        raise BadRequestError(f"unknown exercise '{slug}'")
    return rows[0]["id"]


# ---------------------------------------------------------------- routes

@app.get("/health")
def health():
    return {"ok": True, "service": "formcoach-api", "version": os.environ.get("APP_VERSION", "dev")}


@app.get("/me")
def get_me():
    user = current_user()
    program = db.query(
        """
        SELECT up.id, up.started_at, t.slug, t.name
        FROM user_programs up JOIN program_templates t ON t.id = up.template_id
        WHERE up.user_id = CAST(:uid AS uuid) AND up.active
        """,
        uid=str(user["id"]),
    )
    stats = db.query(
        """
        SELECT count(*) FILTER (WHERE completed_at IS NOT NULL) AS workouts_completed,
               max(completed_at) AS last_workout_at
        FROM workouts WHERE user_id = CAST(:uid AS uuid)
        """,
        uid=str(user["id"]),
    )[0]
    return {**user, "active_program": program[0] if program else None, **stats}


@app.put("/me")
def put_me():
    user = current_user()
    b = body()
    unit = b.get("unit_pref", user["unit_pref"])
    if unit not in ("lb", "kg"):
        raise BadRequestError("unit_pref must be 'lb' or 'kg'")
    name = b.get("display_name", user["display_name"])
    if name is not None and (not isinstance(name, str) or len(name) > 80):
        raise BadRequestError("display_name must be a string up to 80 chars")
    return db.query(
        """
        UPDATE users SET unit_pref = CAST(:u AS unit_kind), display_name = :n
        WHERE id = CAST(:uid AS uuid)
        RETURNING id, email, display_name, unit_pref, created_at
        """,
        u=unit, n=name, uid=str(user["id"]),
    )[0]


@app.get("/exercises")
def list_exercises():
    return db.query("SELECT slug, name, category, increment_lb, form_check_supported FROM exercises ORDER BY id")


@app.get("/programs/templates")
def list_templates():
    return db.query("SELECT slug, name, description, days_per_week, definition FROM program_templates ORDER BY id")


@app.post("/programs")
def start_program():
    """Body: {"template": "full-body-lp", "starting_loads_lb": {"squat": 185, "bench": 135, ...}}"""
    user = current_user()
    b = body()
    tpl = db.query("SELECT id, definition FROM program_templates WHERE slug = :s", s=b.get("template", ""))
    if not tpl:
        raise BadRequestError("unknown template")
    loads = b.get("starting_loads_lb") or {}
    definition = tpl[0]["definition"]

    # One prescription per exercise across the template's days (first occurrence wins).
    per_exercise: dict[str, dict] = {}
    for day in definition["rotation"]:
        for item in definition["days"][day]:
            per_exercise.setdefault(item["exercise"], item)
    missing = [slug for slug in per_exercise if not isinstance(loads.get(slug), (int, float)) or loads[slug] < 0]
    if missing:
        raise BadRequestError(f"starting_loads_lb required for: {', '.join(missing)}")

    c = db.conn()
    c.run("BEGIN")
    try:
        c.run("UPDATE user_programs SET active = false WHERE user_id = CAST(:uid AS uuid) AND active", uid=str(user["id"]))
        up_id = c.run(
            "INSERT INTO user_programs (user_id, template_id) VALUES (CAST(:uid AS uuid), :t) RETURNING id",
            uid=str(user["id"]), t=tpl[0]["id"],
        )[0][0]
        for slug, item in per_exercise.items():
            c.run(
                """
                INSERT INTO prescriptions (user_program_id, exercise_id, sets, reps, load_lb, target_rpe)
                SELECT CAST(:up AS uuid), e.id, :sets, :reps, :load, :rpe FROM exercises e WHERE e.slug = :slug
                """,
                up=str(up_id), sets=item["sets"], reps=item["reps"], load=float(loads[slug]),
                rpe=item.get("target_rpe", 8), slug=slug,
            )
        c.run("COMMIT")
    except Exception:
        c.run("ROLLBACK")
        raise
    metrics.add_metric(name="ProgramStarted", unit=MetricUnit.Count, value=1)
    return Response(status_code=201, content_type="application/json", body=dumps(_current_program(str(user["id"]))))


def _current_program(uid: str) -> dict | None:
    prog = db.query(
        """
        SELECT up.id, up.started_at, t.slug AS template, t.name, t.definition
        FROM user_programs up JOIN program_templates t ON t.id = up.template_id
        WHERE up.user_id = CAST(:uid AS uuid) AND up.active
        """,
        uid=uid,
    )
    if not prog:
        return None
    p = prog[0]
    done = db.query(
        "SELECT count(*) AS n FROM workouts WHERE user_program_id = CAST(:up AS uuid) AND completed_at IS NOT NULL",
        up=str(p["id"]),
    )[0]["n"]
    rotation = p["definition"]["rotation"]
    next_day = rotation[done % len(rotation)]
    rx = {
        r["slug"]: r
        for r in db.query(
            """
            SELECT e.slug, e.name, e.form_check_supported, pr.sets, pr.reps, pr.load_lb, pr.target_rpe
            FROM prescriptions pr JOIN exercises e ON e.id = pr.exercise_id
            WHERE pr.user_program_id = CAST(:up AS uuid)
            """,
            up=str(p["id"]),
        )
    }
    day_items = [rx[i["exercise"]] | {"sets": i["sets"], "reps": i["reps"]} for i in p["definition"]["days"][next_day]]
    return {
        "id": p["id"], "template": p["template"], "name": p["name"], "started_at": p["started_at"],
        "sessions_completed": done, "next_day": next_day, "next_session": day_items,
        "prescriptions": list(rx.values()),
    }


@app.get("/programs/current")
def get_current_program():
    user = current_user()
    prog = _current_program(str(user["id"]))
    if not prog:
        raise NotFoundError("no active program")
    return prog


@app.post("/workouts")
def start_workout():
    """Starts the next session of the active program. Idempotent with Idempotency-Key."""
    user = current_user()
    key = idem_key()
    if key:
        existing = db.query(
            "SELECT id FROM workouts WHERE idempotency_key = :k AND user_id = CAST(:uid AS uuid)",
            k=key, uid=str(user["id"]),
        )
        if existing:
            return _workout(str(user["id"]), str(existing[0]["id"]))
    prog = _current_program(str(user["id"]))
    if not prog:
        raise BadRequestError("start a program first")
    open_w = db.query(
        """SELECT id FROM workouts WHERE user_program_id = CAST(:up AS uuid) AND completed_at IS NULL
           ORDER BY started_at DESC LIMIT 1""",
        up=str(prog["id"]),
    )
    if open_w:  # resume rather than create a duplicate session
        return _workout(str(user["id"]), str(open_w[0]["id"]))
    wid = db.query(
        """
        INSERT INTO workouts (user_id, user_program_id, session_index, day_key, idempotency_key)
        VALUES (CAST(:uid AS uuid), CAST(:up AS uuid), :idx, :day, :k) RETURNING id
        """,
        uid=str(user["id"]), up=str(prog["id"]), idx=prog["sessions_completed"], day=prog["next_day"], k=key,
    )[0]["id"]
    metrics.add_metric(name="WorkoutStarted", unit=MetricUnit.Count, value=1)
    return Response(status_code=201, content_type="application/json", body=dumps(_workout(str(user["id"]), str(wid))))


def _workout(uid: str, wid: str) -> dict:
    w = db.query(
        """
        SELECT w.id, w.session_index, w.day_key, w.started_at, w.completed_at, w.user_program_id, t.definition
        FROM workouts w
        LEFT JOIN user_programs up ON up.id = w.user_program_id
        LEFT JOIN program_templates t ON t.id = up.template_id
        WHERE w.id = CAST(:wid AS uuid) AND w.user_id = CAST(:uid AS uuid)
        """,
        wid=wid, uid=uid,
    )
    if not w:
        raise NotFoundError("workout not found")
    w = w[0]
    sets = db.query(
        """
        SELECT s.id, e.slug AS exercise, s.set_no, s.load_lb, s.reps, s.rpe, s.source, s.created_at
        FROM set_logs s JOIN exercises e ON e.id = s.exercise_id
        WHERE s.workout_id = CAST(:wid AS uuid) ORDER BY s.created_at
        """,
        wid=wid,
    )
    plan = []
    if w["definition"] and w["day_key"]:
        rx = {
            r["slug"]: r
            for r in db.query(
                """SELECT e.slug, e.name, e.form_check_supported, pr.load_lb, pr.target_rpe
                   FROM prescriptions pr JOIN exercises e ON e.id = pr.exercise_id
                   WHERE pr.user_program_id = CAST(:up AS uuid)""",
                up=str(w["user_program_id"]),
            )
        }
        plan = [rx[i["exercise"]] | {"sets": i["sets"], "reps": i["reps"]} for i in w["definition"]["days"][w["day_key"]]]
    del w["definition"]
    return {**w, "plan": plan, "sets": sets}


@app.get("/workouts")
def list_workouts():
    user = current_user()
    limit = min(int(app.current_event.get_query_string_value("limit", "20")), 100)
    return db.query(
        """
        SELECT w.id, w.day_key, w.started_at, w.completed_at,
               count(s.id) AS set_count,
               coalesce(sum(s.load_lb * s.reps), 0) AS volume_lb
        FROM workouts w LEFT JOIN set_logs s ON s.workout_id = w.id
        WHERE w.user_id = CAST(:uid AS uuid)
        GROUP BY w.id ORDER BY w.started_at DESC LIMIT :lim
        """,
        uid=str(user["id"]), lim=limit,
    )


@app.get("/workouts/<workout_id>")
def get_workout(workout_id: str):
    user = current_user()
    return _workout(str(user["id"]), require_uuid(workout_id, "workout"))


@app.post("/workouts/<workout_id>/sets")
def log_set(workout_id: str):
    """Body: {"exercise": "squat", "load_lb": 225, "reps": 5, "rpe": 8, "source": "manual|voice|form"}"""
    user = current_user()
    require_uuid(workout_id, "workout")
    b = body()
    key = idem_key()
    if key:
        dup = db.query("SELECT id FROM set_logs WHERE idempotency_key = :k", k=key)
        if dup:
            return _set(str(user["id"]), str(dup[0]["id"]))

    load, reps, rpe = b.get("load_lb"), b.get("reps"), b.get("rpe")
    if not isinstance(load, (int, float)) or load < 0 or load > 2000:
        raise BadRequestError("load_lb must be a number between 0 and 2000")
    if not isinstance(reps, int) or not 0 <= reps <= 100:
        raise BadRequestError("reps must be an integer between 0 and 100")
    if rpe is not None and (not isinstance(rpe, (int, float)) or not 1 <= rpe <= 10):
        raise BadRequestError("rpe must be between 1 and 10")
    source = b.get("source", "manual")
    if source not in ("manual", "voice", "form"):
        raise BadRequestError("source must be manual, voice or form")
    ex = exercise_id(str(b.get("exercise", "")))

    owned = db.query(
        "SELECT completed_at FROM workouts WHERE id = CAST(:w AS uuid) AND user_id = CAST(:uid AS uuid)",
        w=workout_id, uid=str(user["id"]),
    )
    if not owned:
        raise NotFoundError("workout not found")
    if owned[0]["completed_at"] is not None:
        raise ConflictError("workout already completed")

    sid = db.query(
        """
        INSERT INTO set_logs (workout_id, exercise_id, set_no, load_lb, reps, rpe, source, idempotency_key)
        VALUES (CAST(:w AS uuid), :ex,
                (SELECT coalesce(max(set_no), 0) + 1 FROM set_logs WHERE workout_id = CAST(:w AS uuid) AND exercise_id = :ex),
                :load, :reps, :rpe, CAST(:src AS set_source), :k)
        RETURNING id
        """,
        w=workout_id, ex=ex, load=float(load), reps=reps, rpe=None if rpe is None else float(rpe), src=source, k=key,
    )[0]["id"]
    metrics.add_metric(name="SetLogged", unit=MetricUnit.Count, value=1)
    metrics.add_dimension(name="source", value=source)
    return Response(status_code=201, content_type="application/json", body=dumps(_set(str(user["id"]), str(sid))))


def _set(uid: str, sid: str) -> dict:
    rows = db.query(
        """
        SELECT s.id, s.workout_id, e.slug AS exercise, s.set_no, s.load_lb, s.reps, s.rpe, s.source, s.created_at
        FROM set_logs s JOIN workouts w ON w.id = s.workout_id JOIN exercises e ON e.id = s.exercise_id
        WHERE s.id = CAST(:sid AS uuid) AND w.user_id = CAST(:uid AS uuid)
        """,
        sid=sid, uid=uid,
    )
    if not rows:
        raise NotFoundError("set not found")
    r = rows[0]
    return {**r, "e1rm_lb": e1rm(r["load_lb"], r["reps"], r["rpe"])}


@app.patch("/sets/<set_id>")
def patch_set(set_id: str):
    user = current_user()
    current = _set(str(user["id"]), require_uuid(set_id, "set"))
    b = body()
    # DB numerics come back as Decimal; normalise so unchanged fields pass validation.
    load = b.get("load_lb", float(current["load_lb"]))
    reps = b.get("reps", int(current["reps"]))
    rpe = b.get("rpe", None if current["rpe"] is None else float(current["rpe"]))
    if not isinstance(load, (int, float)) or load < 0 or load > 2000:
        raise BadRequestError("load_lb must be a number between 0 and 2000")
    if not isinstance(reps, int) or not 0 <= reps <= 100:
        raise BadRequestError("reps must be an integer between 0 and 100")
    if rpe is not None and (not isinstance(rpe, (int, float)) or not 1 <= rpe <= 10):
        raise BadRequestError("rpe must be between 1 and 10")
    db.query(
        "UPDATE set_logs SET load_lb = :l, reps = :r, rpe = :p WHERE id = CAST(:sid AS uuid)",
        l=float(load), r=reps, p=None if rpe is None else float(rpe), sid=set_id,
    )
    return _set(str(user["id"]), set_id)


@app.delete("/sets/<set_id>")
def delete_set(set_id: str):
    user = current_user()
    _set(str(user["id"]), require_uuid(set_id, "set"))  # ownership check → 404 if not theirs
    db.query("DELETE FROM set_logs WHERE id = CAST(:sid AS uuid)", sid=set_id)
    return Response(status_code=204, content_type="application/json", body="")


@app.post("/workouts/<workout_id>/complete")
def complete_workout(workout_id: str):
    """Phase 1 (fast, deterministic): finish the session and run the progression rules.
    Idempotent: completing twice returns the same adjustment."""
    user = current_user()
    uid = str(user["id"])
    require_uuid(workout_id, "workout")
    w = db.query(
        """SELECT w.id, w.completed_at, w.day_key, w.user_program_id, w.started_at, t.definition
           FROM workouts w JOIN user_programs up ON up.id = w.user_program_id
           JOIN program_templates t ON t.id = up.template_id
           WHERE w.id = CAST(:w AS uuid) AND w.user_id = CAST(:u AS uuid)""",
        w=workout_id, u=uid,
    )
    if not w:
        raise NotFoundError("workout not found")
    w = w[0]
    if w["completed_at"] is not None:
        existing = db.query("SELECT id, changes FROM program_adjustments WHERE workout_id = CAST(:w AS uuid)", w=workout_id)
        if existing:
            return _completion(workout_id, existing[0]["id"], existing[0]["changes"])
        raise ConflictError("workout already completed")

    up = str(w["user_program_id"])
    rx_rows = {
        r["slug"]: r
        for r in db.query(
            """SELECT e.id AS exercise_id, e.slug, e.name, e.increment_lb, pr.load_lb, pr.target_rpe, pr.missed_streak
               FROM prescriptions pr JOIN exercises e ON e.id = pr.exercise_id
               WHERE pr.user_program_id = CAST(:up AS uuid)""",
            up=up,
        )
    }
    logged: dict[str, list[LoggedSet]] = {}
    for s in db.query(
        """SELECT e.slug, s.load_lb, s.reps, s.rpe FROM set_logs s JOIN exercises e ON e.id = s.exercise_id
           WHERE s.workout_id = CAST(:w AS uuid) ORDER BY s.created_at""",
        w=workout_id,
    ):
        logged.setdefault(s["slug"], []).append(
            LoggedSet(float(s["load_lb"]), int(s["reps"]), None if s["rpe"] is None else float(s["rpe"]))
        )
    form = {
        r["slug"]: FormSummary(int(r["checked"]), int(r["flagged"]))
        for r in db.query(
            """SELECT e.slug, count(fr.id) AS checked,
                      count(fr.id) FILTER (WHERE cardinality(array_remove(fr.labels, 'correct')) > 0) AS flagged
               FROM form_analyses fa JOIN form_reps fr ON fr.form_analysis_id = fa.id
               JOIN exercises e ON e.id = fa.exercise_id
               WHERE fa.user_id = CAST(:u AS uuid) AND fa.created_at >= :since
               GROUP BY e.slug""",
            u=uid, since=w["started_at"],
        )
    }

    decisions = []
    for item in w["definition"]["days"][w["day_key"]]:
        r = rx_rows[item["exercise"]]
        rx = Prescription(
            exercise=r["slug"], name=r["name"], sets=item["sets"], reps=item["reps"], load_lb=float(r["load_lb"]),
            target_rpe=float(r["target_rpe"]), increment_lb=float(r["increment_lb"]), missed_streak=int(r["missed_streak"]),
        )
        decisions.append(decide(rx, logged.get(rx.exercise, []), form.get(rx.exercise)).to_dict())

    c = db.conn()
    c.run("BEGIN")
    try:
        for d in decisions:
            c.run(
                """UPDATE prescriptions SET load_lb = :l, missed_streak = :m, updated_at = now()
                   WHERE user_program_id = CAST(:up AS uuid) AND exercise_id = :e""",
                l=d["to_lb"], m=d["new_missed_streak"], up=up, e=rx_rows[d["exercise"]]["exercise_id"],
            )
        c.run("UPDATE workouts SET completed_at = now() WHERE id = CAST(:w AS uuid)", w=workout_id)
        adj_id = c.run(
            """INSERT INTO program_adjustments (user_program_id, workout_id, changes, rule_trace)
               VALUES (CAST(:up AS uuid), CAST(:w AS uuid), CAST(:ch AS jsonb), CAST(:tr AS jsonb)) RETURNING id""",
            up=up, w=workout_id, ch=dumps(decisions), tr=dumps([{"exercise": d["exercise"], "rule": d["rule"], "inputs": d["inputs"]} for d in decisions]),
        )[0][0]
        c.run("COMMIT")
    except Exception:
        c.run("ROLLBACK")
        raise
    for d in decisions:
        metrics.add_metric(name=f"Rule_{d['rule']}", unit=MetricUnit.Count, value=1)
    metrics.add_metric(name="WorkoutCompleted", unit=MetricUnit.Count, value=1)
    return _completion(workout_id, adj_id, decisions)


def _completion(workout_id: str, adjustment_id: Any, decisions: list[dict]) -> dict:
    stats = db.query(
        """SELECT count(*) AS sets, coalesce(sum(load_lb * reps), 0) AS volume_lb, coalesce(sum(reps), 0) AS reps
           FROM set_logs WHERE workout_id = CAST(:w AS uuid)""",
        w=workout_id,
    )[0]
    return {
        "workout_id": workout_id,
        "adjustment_id": adjustment_id,
        "changes": [d | {"label": RULE_LABELS.get(d["rule"], d["rule"])} for d in decisions],
        "stats": stats,
    }


@app.get("/workouts/<workout_id>/adjustment")
def get_adjustment(workout_id: str):
    """Read-only summary of a completed workout (changes + stats + stored explanation, if any)."""
    user = current_user()
    require_uuid(workout_id, "workout")
    adj = db.query(
        """SELECT pa.id, pa.changes, pa.explanation, pa.llm_provider
           FROM program_adjustments pa JOIN workouts w ON w.id = pa.workout_id
           WHERE pa.workout_id = CAST(:w AS uuid) AND w.user_id = CAST(:u AS uuid)""",
        w=workout_id, u=str(user["id"]),
    )
    if not adj:
        raise NotFoundError("no summary for this workout yet")
    a = adj[0]
    return _completion(workout_id, a["id"], a["changes"]) | {
        "explanation": a["explanation"], "provider": a["llm_provider"],
    }


@app.post("/workouts/<workout_id>/explanation")
def explain_workout(workout_id: str):
    """Phase 2 (slow, LLM): plain-English 'why your plan changed', grounded ONLY on the rule trace.
    Falls back to deterministic text if every LLM provider is down; result is stored once."""
    user = current_user()
    require_uuid(workout_id, "workout")
    adj = db.query(
        """SELECT pa.id, pa.changes, pa.explanation, pa.llm_provider
           FROM program_adjustments pa JOIN workouts w ON w.id = pa.workout_id
           WHERE pa.workout_id = CAST(:w AS uuid) AND w.user_id = CAST(:u AS uuid)""",
        w=workout_id, u=str(user["id"]),
    )
    if not adj:
        raise NotFoundError("complete the workout first")
    adj = adj[0]
    if adj["explanation"]:
        return {"explanation": adj["explanation"], "provider": adj["llm_provider"], "cached": True}

    unit = user["unit_pref"]
    decisions = adj["changes"]

    def show(lb: float) -> str:
        return format_weight(float(lb), unit)  # same formatting as the fallback text

    context = {
        "unit": unit,
        "lifts": [
            {
                "lift": d["name"],
                "rule": d["rule"],
                "rule_meaning": RULE_LABELS.get(d["rule"], d["rule"]),
                "weight_before": show(d["from_lb"]),
                "weight_next_session": show(d["to_lb"]),
                # Unit-free facts only; weights above are already in the user's unit.
                "facts": {k: d["inputs"].get(k) for k in (
                    "target_sets", "target_reps", "target_rpe", "reps_per_set", "avg_rpe",
                    "form_reps_checked", "form_reps_flagged", "missed_streak_before")},
            }
            for d in decisions
        ],
    }
    result = llm.generate("program_change", context, user_id=str(user["id"]))
    if result.get("ok"):
        text, provider = result["text"], result["provider"]
    else:
        text, provider = fallback_explanation(decisions, unit), "fallback"
        metrics.add_metric(name="ExplanationFallback", unit=MetricUnit.Count, value=1)

    db.query(
        "UPDATE program_adjustments SET explanation = :t, llm_provider = :p WHERE id = CAST(:id AS uuid)",
        t=text, p=provider, id=str(adj["id"]),
    )
    return {
        "explanation": text,
        "provider": provider,
        "model": result.get("model"),
        "latency_ms": result.get("latency_ms"),
        "fallback_used": provider == "fallback" or bool(result.get("fallback_used")),
        "cached": bool(result.get("cached")),
        "attempts": result.get("attempts", []),
    }


# ---------------------------------------------------------------- status + chaos (observability)

CHAOS_KEYS = {"gemini", "groq", "stt"}


def is_admin() -> bool:
    groups = claims().get("cognito:groups", "")
    # Cognito REST authorizer passes groups as a string, e.g. "[admin]" or "admin".
    return "admin" in (groups if isinstance(groups, list) else str(groups).strip("[]").replace(",", " ").split())


@app.get("/status")
def status():
    """Deep health check: every dependency probed in parallel, plus recent AI success rates."""
    import time as _time
    from concurrent.futures import ThreadPoolExecutor

    current_user()

    def timed(fn):
        t0 = _time.perf_counter()
        try:
            detail = fn()
            ok = not (isinstance(detail, dict) and (detail.get("errorMessage") or detail.get("error")))
            return {"ok": ok, "latency_ms": round((_time.perf_counter() - t0) * 1000), "detail": detail}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "latency_ms": round((_time.perf_counter() - t0) * 1000), "error": str(e)[:200]}

    chaos = llm.chaos_settings()
    checks = {
        "database": lambda: db.query("SELECT now() AS now, (SELECT count(*) FROM users) AS users")[0],
        "llm": lambda: llm.invoke_json(llm.GATEWAY_FUNCTION, {"task": "probe", "chaos": chaos}),
        "speech_to_text": lambda: llm.invoke_json(llm.STT_FUNCTION, {"warmup": True}),
        "form_model": lambda: llm.invoke_json(llm.FORM_FUNCTION, {"warmup": True}),
    }
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {k: pool.submit(timed, fn) for k, fn in checks.items() if k != "database"}
        results = {"database": timed(checks["database"])}  # pg8000 connection isn't thread-safe: run on this thread
        results |= {k: f.result() for k, f in futures.items()}

    providers = (results["llm"].get("detail") or {}).get("providers", {})
    if chaos.get("stt") == "down":
        results["speech_to_text"]["chaos"] = "down"
    recent = db.query(
        """SELECT kind, provider, count(*) AS calls, round(100.0 * avg(ok::int), 1) AS success_pct,
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms
           FROM ai_calls WHERE created_at > now() - interval '24 hours'
           GROUP BY kind, provider ORDER BY kind, provider"""
    )
    # down: no database → nothing works. degraded: an AI dependency/provider failing (fallbacks cover it).
    degraded = [k for k, v in results.items() if not v["ok"]] + [f"llm:{p}" for p, v in providers.items() if not v.get("ok")]
    state = "down" if not results["database"]["ok"] else ("degraded" if degraded else "ok")
    return {
        "status": state,
        "degraded": degraded,
        "checks": results,
        "llm_providers": providers,
        "chaos": chaos,
        "recent_ai_calls_24h": recent,
        "version": os.environ.get("APP_VERSION", "dev"),
    }


@app.get("/admin/chaos")
def get_chaos():
    current_user()
    if not is_admin():
        return problem(403, "Forbidden", "Admins only.")
    return {"chaos": llm.chaos_settings()}


@app.put("/admin/chaos")
def put_chaos():
    """Failure injection for demos: {"gemini": "down"|null, "groq": ..., "stt": ...}."""
    user = current_user()
    if not is_admin():
        return problem(403, "Forbidden", "Admins only.")
    b = body()
    bad = set(b) - CHAOS_KEYS
    if bad or any(v not in (None, "down") for v in b.values()):
        raise BadRequestError(f"allowed keys {sorted(CHAOS_KEYS)} with value 'down' or null")
    current = llm.chaos_settings()
    for k, v in b.items():
        if v is None:
            current.pop(k, None)
        else:
            current[k] = v
    db.query(
        """INSERT INTO app_settings (key, value, updated_by) VALUES ('chaos', CAST(:v AS jsonb), CAST(:u AS uuid))
           ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now(), updated_by = EXCLUDED.updated_by""",
        v=dumps(current), u=str(user["id"]),
    )
    logger.warning({"chaos_changed": current, "by": str(user["id"])})
    metrics.add_metric(name="ChaosToggle", unit=MetricUnit.Count, value=1)
    return {"chaos": current}


# ---------------------------------------------------------------- form check

FORM_EXERCISES = {"squat", "lunge", "plank", "bicep-curl"}
MAX_FRAMES = 1800  # 2 min at 15 fps

ISSUE_TEXT = {
    "shallow": "Some reps stopped above parallel: sit a little deeper until your hips reach knee height.",
    "knees_caving_in": "Your knees drifted inward at the bottom: push them out over your toes.",
    "knees_too_wide": "Your knees pushed out wider than your feet: keep them tracking over your toes.",
    "stance_too_narrow": "Your stance was narrow: set your feet about shoulder width or a little wider.",
    "stance_too_wide": "Your stance was very wide: bring your feet in toward shoulder width.",
    "knee_over_toe": "Your front knee travelled past your toes: take a slightly longer step.",
    "knee_angle_out_of_range": "Aim for roughly a 90-degree bend in both knees at the bottom of the lunge.",
    "high_back": "Your hips were too high: lower them until your body is one straight line.",
    "low_back": "Your hips sagged: squeeze your glutes and brace your abs to stay straight.",
    "weak_peak_contraction": "Curl all the way up and squeeze at the top of each rep.",
    "loose_upper_arm": "Your upper arm swung forward: pin your elbows to your sides.",
    "lean_back": "You leaned back to finish reps: stay upright and use a lighter weight if needed.",
}


@app.post("/form-analyses")
def create_form_analysis():
    """Body: {exercise, fps, frames: [[ [x,y,z,v] * 33 ] * N], workout_id?}. Pose estimation already
    happened on-device; only landmarks arrive here (privacy: video never leaves the phone)."""
    user = current_user()
    b = body()
    exercise = b.get("exercise")
    frames = b.get("frames")
    fps = b.get("fps", 15)
    if exercise not in FORM_EXERCISES:
        raise BadRequestError(f"form check supports: {', '.join(sorted(FORM_EXERCISES))}")
    if not isinstance(frames, list) or not frames or len(frames) > MAX_FRAMES:
        raise BadRequestError(f"frames must be a non-empty list of at most {MAX_FRAMES} frames")
    if not isinstance(fps, (int, float)) or not 5 <= fps <= 60:
        raise BadRequestError("fps must be between 5 and 60")

    result = llm.analyze_form(exercise, float(fps), frames)
    if "error" in result or "errorMessage" in result:
        raise BadRequestError(result.get("error") or "form model failed")

    ex_id = exercise_id(exercise)
    summary = {k: v for k, v in result.items() if k != "reps"}
    c = db.conn()
    c.run("BEGIN")
    try:
        fa_id = c.run(
            """INSERT INTO form_analyses (user_id, exercise_id, model_version, rep_count, summary)
               VALUES (CAST(:u AS uuid), :e, :v, :n, CAST(:s AS jsonb)) RETURNING id""",
            u=str(user["id"]), e=ex_id, v=result["model_version"], n=result["rep_count"], s=dumps(summary),
        )[0][0]
        for r in result["reps"]:
            m = r["metrics"]
            c.run(
                """INSERT INTO form_reps (form_analysis_id, rep_no, depth_deg, ecc_ms, con_ms, stance_ratio, knee_ratio, labels, score)
                   VALUES (CAST(:fa AS uuid), :n, :d, :ecc, :con, :sr, :kr, CAST(:l AS text[]), :sc)""",
                fa=str(fa_id), n=r["rep_no"], d=m.get("min_knee_deg") or m.get("peak_elbow_deg"), ecc=r["ecc_ms"], con=r["con_ms"],
                sr=m.get("foot_shoulder_ratio"), kr=m.get("knee_foot_ratio"),
                l="{" + ",".join(r["labels"]) + "}", sc=r["score"],
            )
        c.run("COMMIT")
    except Exception:
        c.run("ROLLBACK")
        raise
    metrics.add_metric(name="FormAnalysis", unit=MetricUnit.Count, value=1)
    metrics.add_metric(name="FormInferenceMs", unit=MetricUnit.Milliseconds, value=result.get("inference_ms", 0))
    return Response(status_code=201, content_type="application/json", body=dumps({"id": fa_id, **result}))


def _form_row(uid: str, fa_id: str) -> dict:
    rows = db.query(
        """SELECT fa.id, e.slug AS exercise, e.name, fa.summary, fa.rep_count, fa.llm_feedback, fa.llm_provider, fa.created_at
           FROM form_analyses fa JOIN exercises e ON e.id = fa.exercise_id
           WHERE fa.id = CAST(:id AS uuid) AND fa.user_id = CAST(:u AS uuid)""",
        id=fa_id, u=uid,
    )
    if not rows:
        raise NotFoundError("form analysis not found")
    r = rows[0]
    r["reps"] = db.query(
        """SELECT rep_no, depth_deg, ecc_ms, con_ms, stance_ratio, knee_ratio, labels, score
           FROM form_reps WHERE form_analysis_id = CAST(:id AS uuid) ORDER BY rep_no""",
        id=fa_id,
    )
    return r


@app.get("/form-analyses/<analysis_id>")
def get_form_analysis(analysis_id: str):
    user = current_user()
    return _form_row(str(user["id"]), require_uuid(analysis_id, "form analysis"))


@app.post("/form-analyses/<analysis_id>/cues")
def form_cues(analysis_id: str):
    """Phase 2: LLM coaching cues grounded on the per-rep model output. Deterministic fallback."""
    user = current_user()
    fa = _form_row(str(user["id"]), require_uuid(analysis_id, "form analysis"))
    if fa["llm_feedback"]:
        return {"cues": fa["llm_feedback"], "provider": fa["llm_provider"], "cached": True}
    s = fa["summary"]
    context = {
        "exercise": fa["name"],
        "rep_count": fa["rep_count"],
        "duration_s": s.get("duration_s"),
        "issues_by_rep_count": s.get("summary", {}).get("issues", {}),
        "reps": [
            {"rep": r["rep_no"], "labels": r["labels"], "lowering_ms": r["ecc_ms"], "lifting_ms": r["con_ms"],
             "deepest_joint_angle_deg": None if r["depth_deg"] is None else round(float(r["depth_deg"]))}
            for r in fa["reps"]
        ],
        "camera_quality": s.get("quality"),
        "label_meanings": {k: v for k, v in ISSUE_TEXT.items() if k in s.get("summary", {}).get("issues", {})},
    }
    result = llm.generate("form_cues", context, user_id=str(user["id"]))
    if result.get("ok"):
        text, provider = result["text"], result["provider"]
    else:
        issues = s.get("summary", {}).get("issues", {})
        lines = [ISSUE_TEXT[k] for k, _ in sorted(issues.items(), key=lambda kv: -kv[1]) if k in ISSUE_TEXT][:3]
        text = " ".join(lines) or "Every rep looked solid. Keep the same setup and tempo next set."
        provider = "fallback"
    db.query(
        "UPDATE form_analyses SET llm_feedback = :t, llm_provider = :p WHERE id = CAST(:id AS uuid)",
        t=text, p=provider, id=analysis_id,
    )
    return {"cues": text, "provider": provider, "cached": False, "latency_ms": result.get("latency_ms")}


# ---------------------------------------------------------------- voice logging

@app.post("/voice-logs")
def create_voice_log():
    """Body: {audio_b64, mime}. Hedged STT (self-hosted Whisper → Groq) → rules parser → LLM parser
    only if the rules aren't confident. Returns a parsed set for the user to confirm (not saved)."""
    import time as _time

    from voiceparse import parse

    user = current_user()
    b = body()
    audio, mime = b.get("audio_b64"), str(b.get("mime", "audio/webm"))
    if not isinstance(audio, str) or not audio or len(audio) > 2_000_000:
        raise BadRequestError("audio_b64 required (max ~1.5 MB)")
    t0 = _time.perf_counter()
    stt = llm.transcribe(audio, mime, user_id=str(user["id"]))
    if not stt.get("ok"):
        metrics.add_metric(name="VoiceSttFailed", unit=MetricUnit.Count, value=1)
        return problem(503, "Speech recognition unavailable", "Couldn't transcribe that. Try again or type the set in.")
    transcript = stt["text"]
    parsed, parser = parse(transcript), "rules"
    if parsed["confidence"] < 0.9:
        allowed = [r["slug"] for r in db.query("SELECT slug FROM exercises ORDER BY id")]
        llm_out = llm.generate("voice_parse", {"transcript": transcript, "allowed_exercises": allowed}, user_id=str(user["id"]))
        j = llm_out.get("json") if llm_out.get("ok") else None
        if isinstance(j, dict) and j.get("reps") is not None:
            parser = "llm"
            parsed |= {k: j.get(k) for k in ("exercise", "load", "unit", "reps", "rpe")} | {"confidence": float(j.get("confidence") or 0.7)}
            if parsed["exercise"] not in allowed:
                parsed["exercise"] = None
    total_ms = round((_time.perf_counter() - t0) * 1000)

    load_lb = None
    if parsed.get("load") is not None:
        unit = parsed.get("unit") or user["unit_pref"]
        load_lb = round(float(parsed["load"]) * (2.2046226218 if unit == "kg" else 1), 1)
    vl_id = db.query(
        """INSERT INTO voice_logs (user_id, transcript, parsed, parser, stt_provider, latency_ms)
           VALUES (CAST(:u AS uuid), :t, CAST(:p AS jsonb), CAST(:pa AS parser_kind), :s, :l) RETURNING id""",
        u=str(user["id"]), t=transcript, p=dumps(parsed), pa=parser, s=stt.get("provider"), l=total_ms,
    )[0]["id"]
    metrics.add_metric(name=f"VoiceParse_{parser}", unit=MetricUnit.Count, value=1)
    metrics.add_metric(name="VoiceLatencyMs", unit=MetricUnit.Milliseconds, value=total_ms)
    return {
        "id": vl_id, "transcript": transcript, "parser": parser, "stt_provider": stt.get("provider"),
        "stt_ms": stt.get("latency_ms"), "total_ms": total_ms, "hedged": stt.get("hedged", False),
        "exercise": parsed.get("exercise"), "load_lb": load_lb, "reps": parsed.get("reps"), "rpe": parsed.get("rpe"),
        "same_weight": parsed.get("same_weight", False), "confidence": parsed.get("confidence"),
    }


@app.get("/progress/<exercise>")
def progress(exercise: str):
    """Best estimated 1RM per workout + all-time PR for one exercise."""
    user = current_user()
    ex = exercise_id(exercise)
    rows = db.query(
        """
        SELECT w.id AS workout_id, w.started_at, s.load_lb, s.reps, s.rpe
        FROM set_logs s JOIN workouts w ON w.id = s.workout_id
        WHERE w.user_id = CAST(:uid AS uuid) AND s.exercise_id = :ex AND s.reps > 0
        ORDER BY w.started_at
        """,
        uid=str(user["id"]), ex=ex,
    )
    best: dict[str, dict] = {}
    for r in rows:
        est = e1rm(r["load_lb"], r["reps"], r["rpe"])
        k = str(r["workout_id"])
        if k not in best or est > best[k]["e1rm_lb"]:
            best[k] = {"workout_id": k, "date": r["started_at"], "e1rm_lb": est,
                       "top_set": {"load_lb": r["load_lb"], "reps": r["reps"], "rpe": r["rpe"]}}
    series = list(best.values())
    pr = max(series, key=lambda x: x["e1rm_lb"]) if series else None
    return {"exercise": exercise, "series": series, "pr": pr}


# ---------------------------------------------------------------- entrypoint

@logger.inject_lambda_context(correlation_id_path="requestContext.requestId", clear_state=True)
@metrics.log_metrics
def handler(event, context):
    return app.resolve(event, context)
