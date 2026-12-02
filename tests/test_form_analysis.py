"""Form analysis tests using REAL MediaPipe frames from the Exercise-Correction squat test set.

The CSV holds labelled single frames (9 landmarks each). We stitch genuine "up" and "down"
frames into a 3-rep sequence and fill the landmarks the squat model doesn't use, then check
the ONNX stage model + segmentation count the reps.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/ai/form_model"))
CSV = ROOT / "ml/vendor/exercise-correction/core/squat_model/test.csv"

import analysis  # noqa: E402

pytestmark = pytest.mark.skipif(not CSV.exists(), reason="run ml/vendor/fetch.sh first")


def frames_from_rows(rows: pd.DataFrame) -> np.ndarray:
    lms = analysis.SPEC["models"]["squat_stage"]["landmarks"]
    out = np.zeros((len(rows), 33, 4), dtype=np.float32)
    out[:, :, 3] = 0.9
    for name in lms:
        cols = [f"{name.lower()}_{k}" for k in "xyzv"]
        out[:, analysis.LM[name], :] = rows[cols].to_numpy()
    # Feet from ankles (slightly forward) so stance rules have something sensible to measure.
    for side in ("LEFT", "RIGHT"):
        out[:, analysis.LM[f"{side}_FOOT_INDEX"]] = out[:, analysis.LM[f"{side}_ANKLE"]] + [0, 0.03, 0, 0]
    return out


def squat_sequence(reps: int = 3) -> np.ndarray:
    df = pd.read_csv(CSV)
    up = df[df["label"].isin(["up", 1, "1"])].head(200)
    down = df[df["label"].isin(["down", 0, "0"])].head(200)
    blocks, i = [], 0
    for _ in range(reps):
        blocks += [up.iloc[i : i + 8], down.iloc[i : i + 10]]
        i += 10
    blocks.append(up.iloc[i : i + 8])
    return frames_from_rows(pd.concat(blocks))


def test_squat_counts_reps_on_real_frames():
    f = squat_sequence(3)
    result = analysis.analyze("squat", f.tolist(), fps=15)
    assert result["rep_count"] == 3
    assert all(r["con_ms"] > 0 for r in result["reps"])
    assert result["model_version"].startswith("exercise-correction@")


def test_rejects_wrong_shape_and_short_clips():
    with pytest.raises(ValueError):
        analysis.analyze("squat", [[[0, 0, 0, 1]] * 10], fps=15)
    with pytest.raises(ValueError):
        analysis.analyze("squat", np.zeros((3, 33, 4)).tolist(), fps=15)
    with pytest.raises(ValueError):
        analysis.analyze("bench", np.zeros((30, 33, 4)).tolist(), fps=15)


def test_every_exercise_runs_end_to_end():
    f = squat_sequence(2)
    for ex in ("squat", "lunge", "plank", "bicep-curl"):
        r = analysis.analyze(ex, f.tolist(), fps=15)
        assert {"reps", "summary", "quality"} <= r.keys()


def test_angle_matches_authors_formula():
    a, b, c = np.array([0.0, 0.0]), np.array([1.0, 0.0]), np.array([1.0, 1.0])
    assert round(float(analysis.angle(a, b, c)), 1) == 90.0
