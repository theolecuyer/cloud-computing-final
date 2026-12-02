import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/core/api"))

from voiceparse import parse, words_to_number  # noqa: E402


@pytest.mark.parametrize("words,n", [
    ("two twenty five", 225), ("four oh five", 405), ("one thirty five", 135), ("three fifteen", 315),
    ("three hundred and fifteen", 315), ("eight", 8), ("twenty", 20), ("ninety five", 95), ("one hundred", 100),
])
def test_gym_speak_numbers(words, n):
    assert words_to_number(words.split()) == n


@pytest.mark.parametrize("text,load,reps,rpe,exercise,unit", [
    ("225 for 5.", 225, 5, None, None, None),
    ("225 for 5 at RPE 8.", 225, 5, 8, None, None),
    ("two twenty five for five at RPE eight", 225, 5, 8, None, None),
    ("Squat 315 for 3.", 315, 3, None, "squat", None),
    ("Bench press 135 for 8 reps.", 135, 8, None, "bench", None),
    ("Deadlift 405 for 1 at RPE 9.5.", 405, 1, 9.5, "deadlift", None),
    ("deadlift four oh five for one at RPE nine and a half", 405, 1, 9.5, "deadlift", None),
    ("100 kg x 5", 100, 5, None, None, "kg"),
    ("8 reps at 135 pounds", 135, 8, None, None, "lb"),
    ("overhead press 95 by 6 rpe 7", 95, 6, 7, "ohp", None),
])
def test_parses_common_phrasings(text, load, reps, rpe, exercise, unit):
    p = parse(text)
    assert (p["load"], p["reps"], p["rpe"], p["exercise"]) == (load, reps, rpe, exercise)
    if unit:
        assert p["unit"] == unit
    assert p["confidence"] >= 0.9


def test_same_weight():
    p = parse("Same weight for 6.")
    assert p["same_weight"] and p["reps"] == 6 and p["confidence"] >= 0.9


@pytest.mark.parametrize("text", ["um that felt heavy", "squat", "225"])
def test_low_confidence_when_incomplete(text):
    assert parse(text)["confidence"] < 0.5
