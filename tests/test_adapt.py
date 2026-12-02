"""Unit tests for the progression rules (services/core/api/adapt.py)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services/core/api"))

from adapt import FormSummary, LoggedSet, Prescription, decide, e1rm, fallback_explanation, round_down_to, round_to  # noqa: E402


def rx(**kw):
    base = dict(exercise="squat", name="Back Squat", sets=3, reps=5, load_lb=225, target_rpe=8, increment_lb=10)
    return Prescription(**(base | kw))


def sets(*reps, load=225, rpe=None):
    return [LoggedSet(load, r, rpe) for r in reps]


def test_progress_when_all_reps_hit_at_or_below_target_rpe():
    d = decide(rx(), sets(5, 5, 5, rpe=8))
    assert (d.rule, d.to_lb, d.new_missed_streak) == ("progress", 235, 0)


def test_progress_without_rpe_logged():
    assert decide(rx(), sets(5, 5, 5)).rule == "progress"


def test_upper_body_uses_its_own_increment():
    d = decide(rx(exercise="bench", name="Bench", increment_lb=5, load_lb=135), sets(5, 5, 5, load=135, rpe=7))
    assert d.to_lb == 140


def test_small_step_when_slightly_above_target_rpe():
    d = decide(rx(), sets(5, 5, 5, rpe=8.5))
    assert (d.rule, d.to_lb) == ("small_step", 230)


def test_hold_when_much_harder_than_planned():
    d = decide(rx(), sets(5, 5, 5, rpe=9.5))
    assert (d.rule, d.to_lb) == ("rpe_hold", 225)


def test_form_first_hold_beats_progress():
    d = decide(rx(), sets(5, 5, 5, rpe=7), FormSummary(reps_checked=15, reps_flagged=6))
    assert (d.rule, d.to_lb) == ("form_hold", 225)
    assert d.inputs["form_flag_ratio"] == 0.4


def test_few_form_flags_do_not_block_progress():
    assert decide(rx(), sets(5, 5, 5, rpe=7), FormSummary(15, 3)).rule == "progress"


def test_first_miss_holds_and_counts_streak():
    d = decide(rx(), sets(5, 5, 3))
    assert (d.rule, d.to_lb, d.new_missed_streak) == ("missed_hold", 225, 1)


def test_second_consecutive_miss_deloads_ten_percent_rounded_to_5():
    d = decide(rx(missed_streak=1), sets(5, 4, 3))
    assert (d.rule, d.to_lb, d.new_missed_streak) == ("missed_deload", 200, 0)  # 202.5 → rounded down to 200


def test_warmup_sets_are_ignored():
    d = decide(rx(), sets(5, 5, load=135) + sets(5, 5, 5, rpe=8))
    assert d.rule == "progress" and d.inputs["working_sets"] == 3


def test_not_performed_keeps_everything():
    d = decide(rx(missed_streak=1), [])
    assert (d.rule, d.to_lb, d.new_missed_streak) == ("not_performed", 225, 1)


def test_extra_sets_still_count_as_hit():
    assert decide(rx(), sets(5, 5, 5, 5, rpe=7)).rule == "progress"


def test_round_to_plate_steps():
    assert round_to(202.5, 5) == 205  # half-up, not banker's rounding
    assert round_to(231.2, 2.5) == 230
    assert round_to(231.3, 2.5) == 232.5


def test_e1rm_epley_with_rpe():
    assert e1rm(225, 5, None) == 262.5
    assert e1rm(225, 5, 8) == 277.5  # 2 reps in reserve


def test_fallback_explanation_mentions_each_lift_and_units():
    decisions = [decide(rx(), sets(5, 5, 5, rpe=8)).to_dict(), decide(rx(exercise="row", name="Barbell Row"), []).to_dict()]
    text = fallback_explanation(decisions, "lb")
    assert "Back Squat" in text and "225 lb" in text and "235 lb" in text and "Row" not in text
    assert "kg" in fallback_explanation(decisions, "kg")


def test_round_down_to_for_deloads():
    assert round_down_to(202.5, 5) == 200
    assert round_down_to(200, 5) == 200
