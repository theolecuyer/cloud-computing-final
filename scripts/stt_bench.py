"""Benchmark the STT function across engines and clips.

Targets:
  --local                      → Lambda Runtime Interface Emulator at http://localhost:9001
  --function formcoach-stt     → the deployed Lambda (uses the AWS CLI / boto3 credentials)

Usage:
  python3 scripts/stt_bench.py --clips <dir with cN.m4a + phrases.txt> [--local | --function NAME]
"""

from __future__ import annotations

import argparse
import base64
import json
import pathlib
import statistics
import time
import urllib.request

ENGINES = ["whisper-tiny", "whisper-base"]


def invoke_local(payload: dict) -> dict:
    req = urllib.request.Request(
        "http://localhost:9001/2015-03-31/functions/function/invocations",
        data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def make_lambda_invoker(name: str):
    import boto3
    from botocore.config import Config

    client = boto3.client("lambda", config=Config(read_timeout=300, retries={"max_attempts": 0}))

    def invoke(payload: dict) -> dict:
        r = client.invoke(FunctionName=name, Payload=json.dumps(payload).encode())
        return json.loads(r["Payload"].read())

    return invoke


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clips", required=True)
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--function")
    ap.add_argument("--engines", default=",".join(ENGINES))
    args = ap.parse_args()
    invoke = invoke_local if args.local else make_lambda_invoker(args.function)

    clips_dir = pathlib.Path(args.clips)
    phrases = dict(line.split("|", 1) for line in (clips_dir / "phrases.txt").read_text().splitlines() if line)

    for engine in args.engines.split(","):
        t = time.perf_counter()
        warm = invoke({"warmup": True, "engine": engine})
        print(f"\n== {engine}: first call (model load{' + COLD START' if warm.get('cold') else ''}) "
              f"{(time.perf_counter() - t) * 1000:.0f} ms round-trip")
        infer = []
        for clip, expected in phrases.items():
            audio = base64.b64encode((clips_dir / f"{clip}.m4a").read_bytes()).decode()
            t = time.perf_counter()
            r = invoke({"audio_b64": audio, "engine": engine})
            rt = (time.perf_counter() - t) * 1000
            if "errorMessage" in r:
                print(f"   {clip}: ERROR {r['errorMessage'][:200]}")
                continue
            infer.append(r["infer_ms"])
            print(f"   {clip} {r['audio_ms']:5d}ms audio | decode {r['decode_ms']:4d} | infer {r['infer_ms']:5d} | "
                  f"round-trip {rt:5.0f} ms | {r['text']!r:55} (said: {expected})")
        if infer:
            print(f"   median infer {statistics.median(infer):.0f} ms, max {max(infer)} ms")


if __name__ == "__main__":
    main()
