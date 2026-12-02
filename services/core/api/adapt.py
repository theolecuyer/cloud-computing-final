"""Adaptive progression: the algorithm DECIDES, the LLM only EXPLAINS.

Pure functions (no DB, no I/O) so every rule is unit-tested. For each exercise in the
completed session we compare what was prescribed with what was logged and emit a change
plus a rule trace (which rule fired, with which inputs). The trace is the only thing the
LLM is allowed to talk about.

Rules, in priority order:
  not_performed      no sets logged                                   → no change
  missed_deload      missed reps for the 2nd session in a row         → −10 %, rounded DOWN to 5 lb
  missed_hold        missed reps (first time)                         → hold, streak +1
  form_hold          reps hit, but >30 % of form-checked reps flagged → hold (form first)
  rpe_hold           reps hit, but avg RPE > target + 1               → hold
  small_step         reps hit, avg RPE in (target, target + 1]        → +½ increment
  progress           reps hit, avg RPE ≤ target (or not given)        → +full increment
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

FORM_FLAG_LIMIT = 0.30
DELOAD = 0.10
MISSES_BEFORE_DELOAD = 2


@dataclass
class Prescription:
    exercise: str
    name: str
    sets: int
    reps: int
    load_lb: float
    target_rpe: float
    increment_lb: float
    missed_streak: int = 0


@dataclass
class LoggedSet:
    load_lb: float
    reps: int
    rpe: float | None = None


@dataclass
class FormSummary:
    reps_checked: int = 0
    reps_flagged: int = 0

    @property
    def flag_ratio(self) -> float | None:
        return self.reps_flagged / self.reps_checked if self.reps_checked else None


@dataclass
class Decision:
    exercise: str
    name: str
    rule: str
    from_lb: float
    to_lb: float
    new_missed_streak: int
    inputs: dict = field(default_factory=dict)

    @property
    def delta_lb(self) -> float:
        return round(self.to_lb - self.from_lb, 1)

    def to_dict(self) -> dict:
        return asdict(self) | {"delta_lb": self.delta_lb}


def round_to(value: float, step: float) -> float:
    """Round half-up to the nearest plate step (5 lb normally, 2.5 lb for micro-loading)."""
    return round(math.floor(value / step + 0.5) * step, 1)


def round_down_to(value: float, step: float) -> float:
    """Round down to a plate step: deloads err on the conservative side."""
    return round(math.floor(value / step + 1e-9) * step, 1)


def decide(rx: Prescription, sets: list[LoggedSet], form: FormSummary | None = None) -> Decision:
    form = form or FormSummary()
    working = [s for s in sets if s.load_lb >= rx.load_lb * 0.9]  # ignore warm-ups
    sets_hit = sum(1 for s in working if s.reps >= rx.reps)
    rpes = [s.rpe for s in working if s.rpe is not None]
    avg_rpe = round(sum(rpes) / len(rpes), 2) if rpes else None
    inputs = {
        "prescribed": f"{rx.sets}x{rx.reps} @ {rx.load_lb:g} lb, target RPE {rx.target_rpe:g}",
        "target_sets": rx.sets,
        "target_reps": rx.reps,
        "target_rpe": rx.target_rpe,
        "sets_logged": len(sets),
        "working_sets": len(working),
        "sets_hit_target_reps": sets_hit,
        "reps_per_set": [s.reps for s in working],
        "avg_rpe": avg_rpe,
        "form_reps_checked": form.reps_checked,
        "form_reps_flagged": form.reps_flagged,
        "missed_streak_before": rx.missed_streak,
    }

    def make(rule: str, to_lb: float, streak: int) -> Decision:
        return Decision(rx.exercise, rx.name, rule, rx.load_lb, to_lb, streak, inputs)

    if not sets:
        return make("not_performed", rx.load_lb, rx.missed_streak)

    hit = sets_hit >= rx.sets
    if not hit:
        streak = rx.missed_streak + 1
        if streak >= MISSES_BEFORE_DELOAD:
            return make("missed_deload", max(round_down_to(rx.load_lb * (1 - DELOAD), 5), 0), 0)
        return make("missed_hold", rx.load_lb, streak)

    ratio = form.flag_ratio
    if ratio is not None and ratio > FORM_FLAG_LIMIT:
        inputs["form_flag_ratio"] = round(ratio, 2)
        return make("form_hold", rx.load_lb, 0)
    if avg_rpe is not None and avg_rpe > rx.target_rpe + 1:
        return make("rpe_hold", rx.load_lb, 0)
    if avg_rpe is not None and avg_rpe > rx.target_rpe:
        step = max(rx.increment_lb / 2, 2.5)
        return make("small_step", round_to(rx.load_lb + step, 2.5), 0)
    return make("progress", round_to(rx.load_lb + rx.increment_lb, 2.5), 0)


def e1rm(load_lb: float, reps: int, rpe: float | None) -> float:
    """Epley estimated 1RM, RPE-adjusted (reps in reserve added to reps performed)."""
    rir = (10 - float(rpe)) if rpe is not None else 0
    return round(float(load_lb) * (1 + (reps + rir) / 30), 1)


RULE_LABELS = {
    "progress": "Weight up",
    "small_step": "Small step up",
    "rpe_hold": "Hold: hard session",
    "form_hold": "Hold: form first",
    "missed_hold": "Hold: missed reps",
    "missed_deload": "Deload",
    "not_performed": "Skipped",
}


def fallback_explanation(decisions: list[dict], unit: str) -> str:
    """Deterministic text used when every LLM provider is unavailable."""
    parts = []
    for d in decisions:
        if d["rule"] == "not_performed":
            continue
        frm, to = _fmt(d["from_lb"], unit), _fmt(d["to_lb"], unit)
        reason = {
            "progress": f"you hit every rep, so it goes from {frm} to {to}",
            "small_step": f"you hit every rep but it was close to your limit, so it moves up a little, to {to}",
            "rpe_hold": f"you hit your reps but it felt harder than planned, so it stays at {frm}",
            "form_hold": f"several reps were flagged by the form check, so it stays at {frm} until your form is solid",
            "missed_hold": f"you came up short on reps, so it stays at {frm} next time",
            "missed_deload": f"you missed reps two sessions in a row, so it drops to {to} to rebuild momentum",
        }[d["rule"]]
        parts.append(f"{d['name']}: {reason}.")
    return " ".join(parts) or "No lifts were logged, so your plan stays the same."


def _fmt(lb: float, unit: str) -> str:
    if unit == "kg":
        kg = math.floor(lb / 2.2046226218 * 2 + 0.5) / 2
        return f"{kg:g} kg"
    return f"{lb:g} lb"
