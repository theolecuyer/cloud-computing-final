"""Self-hosted speech-to-text Lambda (container image, arm64, outside the VPC).

Event:  {"audio_b64": "<base64 webm/opus | mp4/aac | wav>", "engine": "whisper-tiny"|"whisper-base"}
Return: {"text", "engine", "audio_ms", "decode_ms", "infer_ms", "cold"}

Models are baked into the image at build time (no downloads at cold start). Each engine is
loaded lazily on first use and cached for the life of the execution environment.
"""

from __future__ import annotations

import base64
import io
import os
import time

import av
import numpy as np

SR = 16_000
MODELS_DIR = os.environ.get("MODELS_DIR", "/opt/models")
DEFAULT_ENGINE = os.environ.get("STT_ENGINE", "whisper-tiny")
# Biases the decoder toward gym vocabulary and number formatting ("225 for 5").
GYM_PROMPT = "225 for 5. 135 for 8 at RPE 7. Squat, bench, deadlift, overhead press, row, lunge, curl. Pounds, kilos, plates."

_engines: dict[str, object] = {}
_cold = True


def decode(audio: bytes) -> np.ndarray:
    """Any browser recording format → mono float32 PCM @16 kHz (PyAV bundles FFmpeg)."""
    with av.open(io.BytesIO(audio)) as container:
        resampler = av.AudioResampler(format="flt", layout="mono", rate=SR)
        chunks = []
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):  # flush
            chunks.append(out.to_ndarray().reshape(-1))
    return np.concatenate(chunks).astype(np.float32) if chunks else np.zeros(0, np.float32)


def _whisper(size: str):
    from faster_whisper import WhisperModel

    # cpu_threads = vCPUs Lambda gives us at this memory size
    return WhisperModel(f"{MODELS_DIR}/faster-whisper-{size}.en", device="cpu",
                        compute_type="int8", cpu_threads=os.cpu_count() or 2)


def get_engine(name: str):
    if name not in _engines:
        if name == "whisper-tiny":
            _engines[name] = _whisper("tiny")
        elif name == "whisper-base":
            _engines[name] = _whisper("base")
        else:
            raise ValueError(f"unknown engine {name}")
    return _engines[name]


def transcribe(pcm: np.ndarray, engine: str) -> str:
    model = get_engine(engine)
    segments, _ = model.transcribe(
        pcm, language="en", beam_size=1, vad_filter=False,
        initial_prompt=GYM_PROMPT, condition_on_previous_text=False, without_timestamps=True,
    )
    return " ".join(s.text.strip() for s in segments).strip()


def handler(event, _context):
    global _cold
    cold, _cold = _cold, False
    engine = (event or {}).get("engine") or DEFAULT_ENGINE

    if (event or {}).get("warmup"):
        get_engine(engine)
        return {"warm": True, "engine": engine, "cold": cold}

    t0 = time.perf_counter()
    pcm = decode(base64.b64decode(event["audio_b64"]))
    t1 = time.perf_counter()
    text = transcribe(pcm, engine)
    t2 = time.perf_counter()
    return {
        "text": text,
        "engine": engine,
        "audio_ms": round(len(pcm) / SR * 1000),
        "decode_ms": round((t1 - t0) * 1000),
        "infer_ms": round((t2 - t1) * 1000),
        "cold": cold,
    }
