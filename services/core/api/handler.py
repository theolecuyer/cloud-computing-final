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

from shared import db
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


def e1rm(load_lb: float, reps: int, rpe: float | None) -> float:
    """Epley, RPE-adjusted: reps-in-reserve added to performed reps."""
    rir = (10 - float(rpe)) if rpe is not None else 0
    return round(float(load_lb) * (1 + (reps + rir) / 30), 1)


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
