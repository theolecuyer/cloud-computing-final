#!/usr/bin/env bash
# Fetch the pretrained scikit-learn models from Exercise-Correction (MIT, Ngô Hồng Quốc Bảo)
# at a pinned commit. Only small sklearn models + scalers + the notebooks that define features.
# Keras pickles are skipped (they would pull in TensorFlow).
#
# Downloads are untrusted: they land in ml/vendor/exercise-correction/ (gitignored) and the
# pickles are statically scanned by ml/scan_pickles.py BEFORE anything loads them.
set -euo pipefail

REPO="NgoQuocBao1010/Exercise-Correction"
SHA="202a0a802d8d2e3ea42f00e6a8c47da9cafc09d7"
DEST="$(cd "$(dirname "$0")" && pwd)/exercise-correction"
BASE="https://raw.githubusercontent.com/${REPO}/${SHA}"

FILES=(
  LICENSE
  core/squat_model/README.md
  core/squat_model/1.counter_model.ipynb
  core/squat_model/2.analyze_bad_pose.ipynb
  core/squat_model/3.detection.ipynb
  core/squat_model/test.csv
  core/squat_model/model/LR_model.pkl
  core/squat_model/model/SGDC_model.pkl
  core/lunge_model/README.md
  core/lunge_model/4.stage.detection.ipynb
  core/lunge_model/6.err.sklearn.ipynb
  core/lunge_model/9.err.detection.ipynb
  core/lunge_model/model/input_scaler.pkl
  core/lunge_model/model/sklearn/stage_LR_model.pkl
  core/lunge_model/model/sklearn/err_LR_model.pkl
  core/plank_model/README.md
  core/plank_model/5.detection.ipynb
  core/plank_model/model/input_scaler.pkl
  core/plank_model/model/LR_model.pkl
  core/bicep_model/README.md
  core/bicep_model/5.detection.ipynb
  core/bicep_model/model/input_scaler.pkl
  core/bicep_model/model/KNN_model.pkl
)

mkdir -p "$DEST"
for f in "${FILES[@]}"; do
  mkdir -p "$DEST/$(dirname "$f")"
  curl -fsSL "$BASE/$f" -o "$DEST/$f"
  printf '%9s  %s\n' "$(wc -c <"$DEST/$f" | tr -d ' ')" "$f"
done
echo "$SHA" > "$DEST/COMMIT"
