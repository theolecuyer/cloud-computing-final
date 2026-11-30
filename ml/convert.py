"""Convert the Exercise-Correction scikit-learn models to ONNX and prove equivalence.

Run ONCE, offline, in an isolated Python 3.10 venv pinned to scikit-learn 1.1.2 (the version
the authors pickled with), and only AFTER `ml/scan_pickles.py` reports every pickle SAFE:

    python -I ml/convert.py <vendor_dir> <out_dir>

For each exercise it:
  1. loads the (scanned) scaler + classifier pickles,
  2. wraps them in one sklearn Pipeline (scaler → model) so the ONNX graph is self-contained,
  3. converts with skl2onnx (float32 input, probabilities as a plain tensor),
  4. golden-tests ONNX vs pickle: identical labels, probabilities within 1e-4,
     on the authors' squat test.csv plus 2,000 synthetic landmark rows per model,
  5. writes <exercise>_<task>.onnx and features.json (landmark order, classes, thresholds).
"""

from __future__ import annotations

import json
import pickle
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
import pandas as pd
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType
from sklearn.pipeline import Pipeline

# ---- Feature/threshold spec, transcribed from the authors' *detection* notebooks ----
SQUAT_LMS = ["NOSE", "LEFT_SHOULDER", "RIGHT_SHOULDER", "LEFT_HIP", "RIGHT_HIP",
             "LEFT_KNEE", "RIGHT_KNEE", "LEFT_ANKLE", "RIGHT_ANKLE"]
LUNGE_LMS = SQUAT_LMS + ["LEFT_HEEL", "RIGHT_HEEL", "LEFT_FOOT_INDEX", "RIGHT_FOOT_INDEX"]
PLANK_LMS = ["NOSE", "LEFT_SHOULDER", "RIGHT_SHOULDER", "LEFT_ELBOW", "RIGHT_ELBOW",
             "LEFT_WRIST", "RIGHT_WRIST", "LEFT_HIP", "RIGHT_HIP", "LEFT_KNEE", "RIGHT_KNEE",
             "LEFT_ANKLE", "RIGHT_ANKLE", "LEFT_HEEL", "RIGHT_HEEL", "LEFT_FOOT_INDEX",
             "RIGHT_FOOT_INDEX"]
# NB: the bicep notebook lists RIGHT before LEFT for elbow and wrist — order matters.
BICEP_LMS = ["NOSE", "LEFT_SHOULDER", "RIGHT_SHOULDER", "RIGHT_ELBOW", "LEFT_ELBOW",
             "RIGHT_WRIST", "LEFT_WRIST", "LEFT_HIP", "RIGHT_HIP"]

MODELS = [
    # name,           scaler path,                             model path,                                landmarks,  prob threshold, class meaning
    ("squat_stage",  None,                                     "core/squat_model/model/LR_model.pkl",      SQUAT_LMS,  0.7,  {"0": "down", "1": "up"}),
    ("lunge_stage",  "core/lunge_model/model/input_scaler.pkl", "core/lunge_model/model/sklearn/stage_LR_model.pkl", LUNGE_LMS, 0.8, {"I": "init", "M": "mid", "D": "down"}),
    ("lunge_error",  "core/lunge_model/model/input_scaler.pkl", "core/lunge_model/model/sklearn/err_LR_model.pkl",   LUNGE_LMS, 0.8, {"0": "knee_over_toe", "1": "correct"}),  # 6.err.sklearn: L→0, C→1
    ("plank_error",  "core/plank_model/model/input_scaler.pkl", "core/plank_model/model/LR_model.pkl",      PLANK_LMS,  0.6,  {"0": "correct", "1": "high_back", "2": "low_back"}),
    ("bicep_error",  "core/bicep_model/model/input_scaler.pkl", "core/bicep_model/model/KNN_model.pkl",     BICEP_LMS,  0.7,  {"C": "correct", "L": "lean_back"}),
]

# Rule-based checks the authors run alongside the models (transcribed verbatim).
RULES = {
    "squat": {
        "visibility_threshold": 0.6,
        "foot_shoulder_ratio": [1.2, 2.8],
        "knee_foot_ratio": {"up": [0.5, 1.0], "middle": [0.7, 1.0], "down": [0.7, 1.1]},
        "uses_landmarks": ["LEFT_FOOT_INDEX", "RIGHT_FOOT_INDEX", "LEFT_KNEE", "RIGHT_KNEE",
                           "LEFT_SHOULDER", "RIGHT_SHOULDER"],
        "counting": "rep counted on down(p>=0.7) -> up(p>=0.7)",
    },
    "lunge": {
        "knee_angle_down_deg": [60, 135],
        "counting": "rep counted on mid -> down (p>=0.8); error model only evaluated in 'down' stage",
    },
    "plank": {"note": "error model per frame, p>=0.6 else 'unknown'"},
    "bicep": {
        "visibility_threshold": 0.65,
        "stage_down_angle_gt": 120,
        "stage_up_angle_lt": 90,
        "peak_contraction_angle_ge": 60,
        "loose_upper_arm_angle_gt": 40,
        "counting": "per arm: elbow angle >120 = down, <90 after down = up (+1 rep)",
    },
}


def columns(lms: list[str]) -> list[str]:
    return [f"{lm.lower()}_{k}" for lm in lms for k in ("x", "y", "z", "v")]


def synthetic_rows(n_features: int, n: int, rng: np.random.Generator) -> np.ndarray:
    """Plausible MediaPipe-like values: x,y in [0,1], z in [-1,1], visibility in [0,1]."""
    X = rng.uniform(0, 1, size=(n, n_features))
    X[:, 2::4] = rng.uniform(-1, 1, size=(n, n_features // 4))
    return X.astype(np.float32)


def main(vendor: Path, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(486)
    spec: dict = {"source": {
        "project": "Exercise-Correction (MIT) by Ngô Hồng Quốc Bảo",
        "repo": "https://github.com/NgoQuocBao1010/Exercise-Correction",
        "commit": (vendor / "COMMIT").read_text().strip(),
    }, "models": {}, "rules": RULES}
    failures = 0

    for name, scaler_p, model_p, lms, thr, meaning in MODELS:
        model = pickle.load(open(vendor / model_p, "rb"))
        steps = []
        if scaler_p:
            steps.append(("scaler", pickle.load(open(vendor / scaler_p, "rb"))))
        steps.append(("clf", model))
        pipe = Pipeline(steps)
        n_feat = len(lms) * 4
        assert getattr(model, "n_features_in_", n_feat) == n_feat, f"{name}: feature count mismatch"

        onx = convert_sklearn(
            pipe,
            initial_types=[("landmarks", FloatTensorType([None, n_feat]))],
            options={id(model): {"zipmap": False}},
            target_opset=17,
        )
        path = out / f"{name}.onnx"
        path.write_bytes(onx.SerializeToString())

        # ---- Golden test ----
        X = synthetic_rows(n_feat, 2000, rng)
        if name == "squat_stage":
            csv = pd.read_csv(vendor / "core/squat_model/test.csv")
            X = np.vstack([csv[columns(lms)].to_numpy(np.float32), X])
        sess = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        onnx_label, onnx_proba = sess.run(None, {"landmarks": X})
        sk_input = pd.DataFrame(X.astype(np.float64), columns=columns(lms)) if not scaler_p else X.astype(np.float64)
        sk_label = pipe.predict(sk_input)
        sk_proba = pipe.predict_proba(sk_input)
        label_match = float(np.mean(np.asarray(onnx_label).astype(str) == sk_label.astype(str)))
        max_diff = float(np.max(np.abs(onnx_proba - sk_proba)))
        ok = label_match >= 0.999 and max_diff < 1e-4
        failures += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name:12s} feats={n_feat:3d} classes={list(model.classes_)} "
              f"rows={len(X)} label_match={label_match:.4%} max|Δp|={max_diff:.2e} size={path.stat().st_size}B")

        spec["models"][name] = {
            "file": path.name,
            "input": "landmarks",
            "landmarks": lms,
            "feature_order": columns(lms),
            "classes": [str(c) for c in model.classes_],
            "class_meaning": meaning,
            "prob_threshold": thr,
            "scaled_in_graph": bool(scaler_p),
            "estimator": type(model).__name__,
        }

    (out / "features.json").write_text(json.dumps(spec, indent=2))
    print(f"wrote {out / 'features.json'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
