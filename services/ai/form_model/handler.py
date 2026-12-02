"""Self-hosted form model Lambda (container, arm64, outside the VPC).

Event:  {"exercise": "squat|lunge|plank|bicep-curl", "fps": 15, "frames": [[[x, y, z, v] * 33] * N]}
Return: analysis dict (see analysis.analyze) or {"error": "..."}.
"""

from __future__ import annotations

import time

import analysis


def handler(event, _context):
    if (event or {}).get("warmup"):
        analysis._session("squat_stage")
        return {"warm": True, "model_version": analysis.MODEL_VERSION}
    t0 = time.perf_counter()
    try:
        result = analysis.analyze(event["exercise"], event["frames"], float(event.get("fps", 15)))
    except (KeyError, ValueError) as e:
        return {"error": str(e)}
    result["inference_ms"] = round((time.perf_counter() - t0) * 1000)
    return result
