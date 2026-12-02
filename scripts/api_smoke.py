"""End-to-end data-path smoke test for the `formcoach-api` Lambda (Lambda → RDS Proxy → RDS).

Invokes the function directly with API Gateway proxy events that carry Cognito claims, i.e.
exactly what API Gateway forwards after its authorizer has validated a JWT. (The authorizer
itself is covered by curl tests: no/forged token → 401.) Uses a dedicated smoke-test identity
and deletes nothing, so it can be re-run.

Usage: python3 scripts/api_smoke.py [--function formcoach-api]
"""

from __future__ import annotations

import argparse
import json
import time
import uuid

import boto3

CLAIMS = {"sub": "00000000-smoke-test-0000-000000000000", "email": "smoke-test@formcoach.invalid", "name": "Smoke Test"}


def event(method: str, path: str, body: dict | None = None, headers: dict | None = None, query: dict | None = None) -> dict:
    h = {"origin": "https://app.tlecuyer.codes", "content-type": "application/json", **(headers or {})}
    return {
        "resource": path, "path": path, "httpMethod": method,
        "headers": h, "multiValueHeaders": {k: [v] for k, v in h.items()},
        "queryStringParameters": query, "multiValueQueryStringParameters": {k: [v] for k, v in (query or {}).items()} or None,
        "pathParameters": None, "body": json.dumps(body) if body is not None else None, "isBase64Encoded": False,
        "requestContext": {"requestId": str(uuid.uuid4()), "stage": "prod", "httpMethod": method, "resourcePath": path,
                           "authorizer": {"claims": CLAIMS}},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--function", default="formcoach-api")
    fn = ap.parse_args().function
    lam = boto3.client("lambda")

    def call(method, path, body=None, headers=None, query=None, expect=(200,)):
        t = time.perf_counter()
        r = json.loads(lam.invoke(FunctionName=fn, Payload=json.dumps(event(method, path, body, headers, query)))["Payload"].read())
        ms = (time.perf_counter() - t) * 1000
        status = r.get("statusCode")
        data = json.loads(r["body"]) if r.get("body") else None
        ok = status in expect
        print(f"[{'PASS' if ok else 'FAIL'}] {method:6s} {path:42s} → {status} ({ms:4.0f} ms)")
        if not ok:
            print("        ", json.dumps(data)[:400])
            raise SystemExit(1)
        return data

    me = call("GET", "/v1/me")
    print("         user:", me["email"], "| unit:", me["unit_pref"])
    call("PUT", "/v1/me", {"unit_pref": "lb", "display_name": "Smoke Test"})
    call("PUT", "/v1/me", {"unit_pref": "stone"}, expect=(400,))
    ex = call("GET", "/v1/exercises")
    print("         exercises:", ", ".join(e["slug"] for e in ex))
    tpl = call("GET", "/v1/programs/templates")
    prog = call("POST", "/v1/programs", {"template": tpl[0]["slug"], "starting_loads_lb":
                {"squat": 185, "bench": 135, "row": 115, "ohp": 85, "deadlift": 225}}, expect=(201,))
    print("         next session:", prog["next_day"], [(i["slug"], i["sets"], i["reps"], i["load_lb"]) for i in prog["next_session"]])
    call("POST", "/v1/programs", {"template": tpl[0]["slug"], "starting_loads_lb": {"squat": 185}}, expect=(400,))

    key = str(uuid.uuid4())
    w = call("POST", "/v1/workouts", headers={"idempotency-key": key}, expect=(200, 201))
    w2 = call("POST", "/v1/workouts", headers={"idempotency-key": key}, expect=(200, 201))
    assert w["id"] == w2["id"], "idempotency failed"
    print("         workout:", w["id"], "day", w["day_key"], "(same id on retry ✓)")

    skey = str(uuid.uuid4())
    s1 = call("POST", f"/v1/workouts/{w['id']}/sets", {"exercise": "squat", "load_lb": 185, "reps": 5, "rpe": 7.5},
              headers={"idempotency-key": skey}, expect=(201, 200))
    s1b = call("POST", f"/v1/workouts/{w['id']}/sets", {"exercise": "squat", "load_lb": 185, "reps": 5, "rpe": 7.5},
               headers={"idempotency-key": skey}, expect=(201, 200))
    assert s1["id"] == s1b["id"], "set idempotency failed"
    print("         set:", s1["exercise"], s1["load_lb"], "x", s1["reps"], "@", s1["rpe"], "→ e1RM", s1["e1rm_lb"], "(dedup ✓)")
    s2 = call("POST", f"/v1/workouts/{w['id']}/sets", {"exercise": "squat", "load_lb": 185, "reps": 5, "rpe": 8, "source": "voice"}, expect=(201,))
    call("PATCH", f"/v1/sets/{s2['id']}", {"reps": 6})
    call("POST", f"/v1/workouts/{w['id']}/sets", {"exercise": "nope", "load_lb": 1, "reps": 1}, expect=(400,))
    call("GET", f"/v1/workouts/{uuid.uuid4()}", expect=(404,))
    call("GET", "/v1/workouts/not-a-uuid", expect=(404,))
    full = call("GET", f"/v1/workouts/{w['id']}")
    print("         workout has", len(full["sets"]), "sets; plan:", [p["slug"] for p in full["plan"]])
    lst = call("GET", "/v1/workouts", query={"limit": "5"})
    print("         recent workouts:", len(lst), "| volume", lst[0]["volume_lb"], "lb")
    pr = call("GET", "/v1/progress/squat")
    print("         squat PR e1RM:", pr["pr"]["e1rm_lb"] if pr["pr"] else None)
    # Finish the session: squat logged as 2 good sets + 1 more (3×5 @ RPE 7.5/8/6-rep edit), bench + row skipped.
    call("POST", f"/v1/workouts/{w['id']}/sets", {"exercise": "squat", "load_lb": 185, "reps": 5, "rpe": 8}, expect=(201,))
    call("POST", f"/v1/workouts/{w['id']}/sets", {"exercise": "row", "load_lb": 115, "reps": 8, "rpe": 9}, expect=(201,))
    call("POST", f"/v1/workouts/{w['id']}/sets", {"exercise": "row", "load_lb": 115, "reps": 6, "rpe": 9.5}, expect=(201,))
    done = call("POST", f"/v1/workouts/{w['id']}/complete")
    for c in done["changes"]:
        print(f"         {c['name']:15s} {c['rule']:14s} {c['from_lb']:g} → {c['to_lb']:g} lb  ({c['label']})")
    again = call("POST", f"/v1/workouts/{w['id']}/complete")
    assert again["adjustment_id"] == done["adjustment_id"], "complete is not idempotent"
    print("         complete is idempotent ✓  | stats:", done["stats"])
    call("POST", f"/v1/workouts/{w['id']}/sets", {"exercise": "squat", "load_lb": 1, "reps": 1}, expect=(409,))
    ex = call("POST", f"/v1/workouts/{w['id']}/explanation")
    print(f"         explanation via {ex['provider']} ({ex.get('model')}, {ex.get('latency_ms')} ms, fallback={ex['fallback_used']}):")
    print("         ", ex["explanation"])
    ex2 = call("POST", f"/v1/workouts/{w['id']}/explanation")
    assert ex2["cached"] and ex2["explanation"] == ex["explanation"]
    print("         explanation stored + served from DB on repeat ✓")
    nxt = call("GET", "/v1/programs/current")
    print("         next session:", nxt["next_day"], [(i["slug"], i["load_lb"]) for i in nxt["next_session"]])
    call("GET", "/v1/health")
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
