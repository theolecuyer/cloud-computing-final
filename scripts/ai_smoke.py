"""End-to-end smoke test of the AI pipelines through the API Lambda.

  form:  API (VPC) → Lambda endpoint → form-model container (ONNX) → RDS → cues via LLM gateway
  voice: API (VPC) → Lambda endpoint → gateway → STT container (hedge: Groq) → rules/LLM parse → RDS

Usage: python3 scripts/ai_smoke.py --clips <dir with cN.m4a + phrases.txt>
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests"), str(ROOT / "services/ai/form_model")]

import boto3  # noqa: E402

from api_smoke import event  # noqa: E402

lam = boto3.client("lambda")


def call(method, path, body=None):
    t = time.perf_counter()
    r = json.loads(lam.invoke(FunctionName="formcoach-api", Payload=json.dumps(event(method, path, body)))["Payload"].read())
    ms = (time.perf_counter() - t) * 1000
    data = json.loads(r["body"]) if r.get("body") else None
    print(f"[{r.get('statusCode')}] {method} {path} ({ms:.0f} ms)")
    if r.get("statusCode", 500) >= 400:
        print("   ", json.dumps(data)[:400])
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clips", required=True)
    args = ap.parse_args()

    import test_form_analysis as t  # real squat frames from the authors' test set

    frames = [[[round(v, 4) for v in lm] for lm in fr] for fr in t.squat_sequence(3).tolist()]
    fa = call("POST", "/v1/form-analyses", {"exercise": "squat", "fps": 15, "frames": frames})
    if fa and "id" in fa:
        print(f"    reps={fa['rep_count']} inference={fa['inference_ms']} ms model={fa['model_version']}")
        for r in fa["reps"]:
            print(f"    rep {r['rep_no']}: {r['labels']} depth={r['metrics'].get('min_knee_deg')}° ecc={r['ecc_ms']} con={r['con_ms']} score={r['score']}")
        cues = call("POST", f"/v1/form-analyses/{fa['id']}/cues")
        print(f"    cues via {cues['provider']}: {cues['cues']}")
        call("GET", f"/v1/form-analyses/{fa['id']}")
    call("POST", "/v1/form-analyses", {"exercise": "bench", "fps": 15, "frames": frames})

    clips = Path(args.clips)
    phrases = dict(line.split("|", 1) for line in (clips / "phrases.txt").read_text().splitlines() if line)
    for clip, said in list(phrases.items())[:4]:
        audio = base64.b64encode((clips / f"{clip}.m4a").read_bytes()).decode()
        v = call("POST", "/v1/voice-logs", {"audio_b64": audio, "mime": "audio/mp4"})
        if v and "transcript" in v:
            print(f"    said {said!r} → {v['transcript']!r} via {v['stt_provider']} ({v['stt_ms']} ms STT, {v['total_ms']} ms total, "
                  f"hedged={v['hedged']}) → parser={v['parser']} exercise={v['exercise']} load_lb={v['load_lb']} reps={v['reps']} rpe={v['rpe']}")


if __name__ == "__main__":
    main()
