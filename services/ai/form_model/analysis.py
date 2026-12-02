"""Form analysis on MediaPipe Pose landmark sequences.

Hybrid by design:
  * pretrained Hugging Face Exercise-Correction models (ONNX) classify stages / errors per frame,
  * deterministic geometry (joint angles, ratios, tempo) — transcribed from the authors' rules —
    segments reps and measures them,
  * the LLM never sees video, only the structured per-rep output of this module.

Input frames are BlazePose's 33 landmarks as [x, y, z, visibility] in normalised image
coordinates (y grows downwards) — identical for MediaPipe Python (training) and the browser's
@mediapipe/tasks-vision PoseLandmarker (inference).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import onnxruntime as ort

MODELS_DIR = Path(__file__).parent / "models"
SPEC = json.loads((MODELS_DIR / "features.json").read_text())
MODEL_VERSION = f"exercise-correction@{SPEC['source']['commit'][:7]}+rules-v1.1"

LM = {
    "NOSE": 0, "LEFT_SHOULDER": 11, "RIGHT_SHOULDER": 12, "LEFT_ELBOW": 13, "RIGHT_ELBOW": 14,
    "LEFT_WRIST": 15, "RIGHT_WRIST": 16, "LEFT_HIP": 23, "RIGHT_HIP": 24, "LEFT_KNEE": 25,
    "RIGHT_KNEE": 26, "LEFT_ANKLE": 27, "RIGHT_ANKLE": 28, "LEFT_HEEL": 29, "RIGHT_HEEL": 30,
    "LEFT_FOOT_INDEX": 31, "RIGHT_FOOT_INDEX": 32,
}

# Thresholds re-validated on the authors' labelled test set (docs/runbook.md, 2026-12-02):
# squat_stage is 99.4% accurate but under-confident on "down" frames (median p = 0.66), so the
# notebook's 0.7 cut-off discarded 53% of frames. At 0.6: 96% coverage, 100% accuracy on covered.
THRESHOLD_OVERRIDES = {"squat_stage": 0.6}

_sessions: dict[str, ort.InferenceSession] = {}


def _session(name: str) -> ort.InferenceSession:
    if name not in _sessions:
        # Explicit thread counts: with the default (0) ONNX Runtime asks cpuinfo for the core count,
        # which aborts on Lambda arm64 (/sys/devices/system/cpu/possible is not readable there).
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        _sessions[name] = ort.InferenceSession(
            str(MODELS_DIR / SPEC["models"][name]["file"]), sess_options=opts, providers=["CPUExecutionProvider"]
        )
    return _sessions[name]


def classify(name: str, frames: np.ndarray) -> tuple[list[str], np.ndarray]:
    """Run one model on every frame → (class meaning per frame or 'unknown', max prob per frame)."""
    spec = SPEC["models"][name]
    idx = [LM[n] for n in spec["landmarks"]]
    X = frames[:, idx, :].reshape(len(frames), -1).astype(np.float32)
    _, probs = _session(name).run(None, {"landmarks": X})
    classes = spec["classes"]
    best = probs.argmax(axis=1)
    conf = probs.max(axis=1)
    threshold = THRESHOLD_OVERRIDES.get(name, spec["prob_threshold"])
    labels = [spec["class_meaning"][classes[b]] if c >= threshold else "unknown" for b, c in zip(best, conf)]
    return labels, conf


# ----------------------------------------------------------------- geometry

def angle(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """2-D angle ABC in degrees (authors' formula: arctan2 difference, folded to [0, 180])."""
    rad = np.arctan2(c[..., 1] - b[..., 1], c[..., 0] - b[..., 0]) - np.arctan2(a[..., 1] - b[..., 1], a[..., 0] - b[..., 0])
    deg = np.abs(np.degrees(rad))
    return np.where(deg > 180, 360 - deg, deg)


def dist(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.hypot(a[..., 0] - b[..., 0], a[..., 1] - b[..., 1])


def pt(frames: np.ndarray, name: str) -> np.ndarray:
    return frames[:, LM[name], :]


def vis(frames: np.ndarray, *names: str) -> np.ndarray:
    return np.min(np.stack([frames[:, LM[n], 3] for n in names]), axis=0)


def knee_angles(f: np.ndarray) -> np.ndarray:
    left = angle(pt(f, "LEFT_HIP"), pt(f, "LEFT_KNEE"), pt(f, "LEFT_ANKLE"))
    right = angle(pt(f, "RIGHT_HIP"), pt(f, "RIGHT_KNEE"), pt(f, "RIGHT_ANKLE"))
    # Use the better-visible side per frame (side-on video hides one leg).
    lv, rv = vis(f, "LEFT_HIP", "LEFT_KNEE", "LEFT_ANKLE"), vis(f, "RIGHT_HIP", "RIGHT_KNEE", "RIGHT_ANKLE")
    return np.where(lv >= rv, left, right)


def smooth(x: np.ndarray, k: int = 3) -> np.ndarray:
    if len(x) < k:
        return x
    pad = np.pad(x, (k // 2, k // 2), mode="edge")
    return np.convolve(pad, np.ones(k) / k, mode="valid")


# ----------------------------------------------------------------- result types

@dataclass
class Rep:
    rep_no: int
    start: int
    bottom: int
    end: int
    labels: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    def to_dict(self, fps: float) -> dict:
        ecc = (self.bottom - self.start) / fps
        con = (self.end - self.bottom) / fps
        score = max(0, 100 - 25 * len([l for l in self.labels if l != "correct"]))
        return {
            "rep_no": self.rep_no,
            "start_s": round(self.start / fps, 2),
            "end_s": round(self.end / fps, 2),
            "ecc_ms": round(ecc * 1000),
            "con_ms": round(con * 1000),
            "labels": self.labels or ["correct"],
            "metrics": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in self.metrics.items()},
            "score": score,
        }


def _segments(stage: list[str], start_label: str, end_label: str) -> list[tuple[int, int]]:
    """(first frame of a `start_label` run, first frame of the following `end_label`) pairs,
    with 'unknown' frames carried forward (hysteresis like the authors' counter)."""
    reps, cur, begin = [], None, None
    for i, s in enumerate(stage):
        if s == "unknown":
            continue
        if s == start_label and cur != start_label:
            begin = i
        if s == end_label and cur == start_label and begin is not None:
            reps.append((begin, i))
            begin = None
        cur = s
    return reps


# ----------------------------------------------------------------- exercises

def analyze_squat(f: np.ndarray, fps: float) -> tuple[list[Rep], dict]:
    rules = SPEC["rules"]["squat"]
    stage, _ = classify("squat_stage", f)
    knee = smooth(knee_angles(f))
    reps: list[Rep] = []
    for n, (down_at, up_at) in enumerate(_segments(stage, "down", "up"), start=1):
        # Rep spans from the last standing frame before descent to the return to standing.
        start = down_at
        while start > 0 and knee[start - 1] > knee[start] and knee[start - 1] < 175:
            start -= 1
        bottom = down_at + int(np.argmin(knee[down_at : up_at + 1]))
        rep = Rep(n, start, bottom, up_at)
        min_knee = float(knee[bottom])
        rep.metrics["min_knee_deg"] = min_knee

        b = slice(bottom, bottom + 1)
        hip_y = float((f[b, LM["LEFT_HIP"], 1] + f[b, LM["RIGHT_HIP"], 1])[0] / 2)
        knee_y = float((f[b, LM["LEFT_KNEE"], 1] + f[b, LM["RIGHT_KNEE"], 1])[0] / 2)
        rep.metrics["hip_below_knee"] = hip_y >= knee_y
        if min_knee > 100 and hip_y < knee_y:
            rep.labels.append("shallow")

        vt = rules["visibility_threshold"]
        v = vis(f[b], "LEFT_FOOT_INDEX", "RIGHT_FOOT_INDEX", "LEFT_KNEE", "RIGHT_KNEE")[0]
        if v >= vt:
            shoulder_w = dist(pt(f[b], "LEFT_SHOULDER"), pt(f[b], "RIGHT_SHOULDER"))[0]
            foot_w = dist(pt(f[b], "LEFT_FOOT_INDEX"), pt(f[b], "RIGHT_FOOT_INDEX"))[0]
            knee_w = dist(pt(f[b], "LEFT_KNEE"), pt(f[b], "RIGHT_KNEE"))[0]
            if shoulder_w > 0.02 and foot_w > 0.02:  # facing the camera (side-on makes widths ~0)
                fs = round(float(foot_w / shoulder_w), 1)
                kf = round(float(knee_w / foot_w), 1)
                rep.metrics["foot_shoulder_ratio"], rep.metrics["knee_foot_ratio"] = fs, kf
                lo, hi = rules["foot_shoulder_ratio"]
                if fs < lo:
                    rep.labels.append("stance_too_narrow")
                elif fs > hi:
                    rep.labels.append("stance_too_wide")
                klo, khi = rules["knee_foot_ratio"]["down"]
                if kf < klo:
                    rep.labels.append("knees_caving_in")
                elif kf > khi:
                    rep.labels.append("knees_too_wide")
        reps.append(rep)
    return reps, {"stage_frames": _counts(stage)}


def analyze_lunge(f: np.ndarray, fps: float) -> tuple[list[Rep], dict]:
    lo, hi = SPEC["rules"]["lunge"]["knee_angle_down_deg"]
    stage, _ = classify("lunge_stage", f)
    err, _ = classify("lunge_error", f)
    left = smooth(angle(pt(f, "LEFT_HIP"), pt(f, "LEFT_KNEE"), pt(f, "LEFT_ANKLE")))
    right = smooth(angle(pt(f, "RIGHT_HIP"), pt(f, "RIGHT_KNEE"), pt(f, "RIGHT_ANKLE")))
    reps: list[Rep] = []
    for n, (mid_at, down_at) in enumerate(_segments(stage, "mid", "down"), start=1):
        end = down_at
        while end + 1 < len(stage) and stage[end + 1] in ("down", "unknown"):
            end += 1
        window = slice(down_at, end + 1)
        bottom = down_at + int(np.argmin(np.minimum(left, right)[window]))
        rep = Rep(n, mid_at, bottom, min(end + 1, len(f) - 1))
        lk, rk = float(left[bottom]), float(right[bottom])
        rep.metrics.update(left_knee_deg=lk, right_knee_deg=rk)
        if not (lo <= lk <= hi and lo <= rk <= hi):
            rep.labels.append("knee_angle_out_of_range")
        down_err = [e for e in err[window] if e != "unknown"]
        if down_err and down_err.count("knee_over_toe") / len(down_err) > 0.5:
            rep.labels.append("knee_over_toe")
        reps.append(rep)
    return reps, {"stage_frames": _counts(stage)}


def analyze_plank(f: np.ndarray, fps: float) -> tuple[list[Rep], dict]:
    labels, _ = classify("plank_error", f)
    known = [l for l in labels if l != "unknown"]
    share = {k: round(known.count(k) / len(known), 2) for k in ("correct", "high_back", "low_back")} if known else {}
    hold = Rep(1, 0, len(f) // 2, len(f) - 1)
    hold.labels = [k for k in ("high_back", "low_back") if share.get(k, 0) > 0.2]
    hold.metrics.update({f"share_{k}": v for k, v in share.items()}, hold_s=round(len(f) / fps, 1))
    return [hold], {"frame_labels": _counts(labels), "hold_s": round(len(f) / fps, 1)}


def analyze_bicep(f: np.ndarray, fps: float) -> tuple[list[Rep], dict]:
    r = SPEC["rules"]["bicep"]
    posture, _ = classify("bicep_error", f)
    reps: list[Rep] = []
    for side in ("LEFT", "RIGHT"):
        v = vis(f, f"{side}_SHOULDER", f"{side}_ELBOW", f"{side}_WRIST")
        if np.mean(v > r["visibility_threshold"]) < 0.5:
            continue  # arm mostly out of view
        elbow = smooth(angle(pt(f, f"{side}_SHOULDER"), pt(f, f"{side}_ELBOW"), pt(f, f"{side}_WRIST")))
        shoulder = pt(f, f"{side}_SHOULDER")
        projection = shoulder.copy()
        projection[:, 1] = 1.0  # shoulder projected straight down to the image floor
        upper_arm = angle(pt(f, f"{side}_ELBOW"), shoulder, projection)
        state, start = "down", 0
        for i, a in enumerate(elbow):
            if a > r["stage_down_angle_gt"]:
                if state == "up":
                    top = start + int(np.argmin(elbow[start : i + 1]))
                    rep = Rep(len(reps) + 1, start, top, i)
                    rep.metrics.update(arm=side.lower(), peak_elbow_deg=float(elbow[top]),
                                       max_upper_arm_deg=float(np.max(upper_arm[start : i + 1])))
                    if elbow[top] >= r["peak_contraction_angle_ge"]:
                        rep.labels.append("weak_peak_contraction")
                    if rep.metrics["max_upper_arm_deg"] > r["loose_upper_arm_angle_gt"]:
                        rep.labels.append("loose_upper_arm")
                    p = [x for x in posture[start : i + 1] if x != "unknown"]
                    if p and p.count("lean_back") / len(p) > 0.3:
                        rep.labels.append("lean_back")
                    reps.append(rep)
                state, start = "down", i
            elif a < r["stage_up_angle_lt"] and state == "down":
                state = "up"
    reps.sort(key=lambda x: x.start)
    for i, rep in enumerate(reps, start=1):
        rep.rep_no = i
    return reps, {"posture_frames": _counts(posture)}


ANALYZERS = {"squat": analyze_squat, "lunge": analyze_lunge, "plank": analyze_plank, "bicep-curl": analyze_bicep}


def _counts(xs: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out


def analyze(exercise: str, frames: list, fps: float) -> dict:
    if exercise not in ANALYZERS:
        raise ValueError(f"form check not supported for {exercise!r}")
    f = np.asarray(frames, dtype=np.float32)
    if f.ndim != 3 or f.shape[1] != 33 or f.shape[2] != 4:
        raise ValueError("frames must be N x 33 x 4 (x, y, z, visibility)")
    if len(f) < max(5, int(fps)):
        raise ValueError("recording too short: need at least a second of pose data")
    mean_vis = float(np.mean(f[:, :, 3]))
    reps, extra = ANALYZERS[exercise](f, fps)
    rep_dicts = [r.to_dict(fps) for r in reps]
    flagged = [r for r in rep_dicts if r["labels"] != ["correct"]]
    issue_counts: dict[str, int] = {}
    for r in flagged:
        for label in r["labels"]:
            issue_counts[label] = issue_counts.get(label, 0) + 1
    return {
        "exercise": exercise,
        "model_version": MODEL_VERSION,
        "fps": fps,
        "frames": len(f),
        "duration_s": round(len(f) / fps, 1),
        "rep_count": len(rep_dicts) if exercise != "plank" else 0,
        "reps": rep_dicts,
        "summary": {
            "reps_flagged": len(flagged),
            "issues": issue_counts,
            "mean_score": round(sum(r["score"] for r in rep_dicts) / len(rep_dicts)) if rep_dicts else None,
            **extra,
        },
        "quality": {"mean_visibility": round(mean_vis, 2), "low_visibility": mean_vis < 0.6},
    }
