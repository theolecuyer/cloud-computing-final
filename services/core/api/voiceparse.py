"""Deterministic parser for spoken set logs ("225 for 5 at RPE 8", "bench 135 x 8").

Rules first, LLM only when confidence is low: most phrases never need a model call,
which saves ~0.5–1 s and API cost per log (tracked as parser=rules vs parser=llm).
"""

from __future__ import annotations

import re

UNITS = {"lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb", "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilograms": "kg"}

EXERCISE_ALIASES = [
    (r"\b(back\s+)?squats?\b", "squat"),
    (r"\bbench(\s+press)?\b", "bench"),
    (r"\bdead\s?lifts?\b", "deadlift"),
    (r"\b(overhead\s+press|ohp|military\s+press|shoulder\s+press)\b", "ohp"),
    (r"\b(barbell\s+)?rows?\b", "row"),
    (r"\blunges?\b", "lunge"),
    (r"\b(bicep\s+|biceps\s+)?curls?\b", "bicep-curl"),
    (r"\bplanks?\b", "plank"),
]

ONES = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
        "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
        "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
NUMBER_WORDS = set(ONES) | set(TENS) | {"hundred", "and"}


def _two_digit(words: list[str]) -> int | None:
    """'twenty five' → 25, 'five' → 5, 'oh five' → 5."""
    if not words:
        return None
    if len(words) == 1:
        return ONES.get(words[0], TENS.get(words[0]))
    if len(words) == 2 and words[0] in TENS and words[1] in ONES and ONES[words[1]] < 10:
        return TENS[words[0]] + ONES[words[1]]
    if len(words) == 2 and words[0] == "oh" and words[1] in ONES:
        return ONES[words[1]]
    return None


def words_to_number(words: list[str]) -> int | None:
    """Gym-speak numbers: 'two twenty five' → 225, 'four oh five' → 405, 'one thirty five' → 135,
    'three hundred and fifteen' → 315, 'eight' → 8."""
    words = [w for w in words if w != "and"]
    if "hundred" in words:
        i = words.index("hundred")
        head = _two_digit(words[:i]) or 1
        tail = _two_digit(words[i + 1 :]) or 0
        return head * 100 + tail
    whole = _two_digit(words)
    if whole is not None:
        return whole
    # "two twenty five" / "four oh five": leading digit = hundreds, rest = two-digit tail
    if words[0] in ONES and 1 <= ONES[words[0]] <= 9:
        tail = _two_digit(words[1:])
        if tail is not None:
            return ONES[words[0]] * 100 + tail
    return None


def normalise(text: str) -> str:
    t = text.lower().replace("@", " at ").replace("×", " x ")
    t = re.sub(r"(\d)\s*(lbs?|kgs?)\b", r"\1 \2", t)
    t = re.sub(r"[^\w.\s]", " ", t)
    t = re.sub(r"\band a half\b", " point five", t)
    tokens, out, run = t.split(), [], []

    def flush():
        if run:
            n = words_to_number(run)
            out.append(str(n) if n is not None else " ".join(run))
            run.clear()

    for tok in tokens:
        if tok in NUMBER_WORDS and not (tok == "and" and not run):
            run.append(tok)
        else:
            flush()
            out.append(tok)
    flush()
    t = " ".join(out)
    t = re.sub(r"(\d+) point (\d)", r"\1.\2", t)
    return re.sub(r"\s+", " ", t).strip()


NUM = r"(\d+(?:\.\d+)?)"


def parse(transcript: str) -> dict:
    t = normalise(transcript)
    result: dict = {"exercise": None, "load": None, "unit": None, "reps": None, "rpe": None, "same_weight": False}

    for pattern, slug in EXERCISE_ALIASES:
        if re.search(pattern, t):
            result["exercise"] = slug
            break

    m = re.search(rf"\brpe\s*(?:of\s*)?{NUM}", t)
    if m:
        rpe = float(m.group(1))
        result["rpe"] = rpe if 1 <= rpe <= 10 else None
        t = t[: m.start()] + t[m.end() :]

    m = re.search(rf"\b(lb|lbs|pounds?|kgs?|kilos?|kilograms)\b", t)
    if m:
        result["unit"] = UNITS.get(m.group(1), m.group(1))

    if re.search(r"\bsame (weight|load)\b", t):
        result["same_weight"] = True
        m = re.search(rf"\b(?:for|x|times|by)\s*{NUM}", t)
        if m:
            result["reps"] = int(float(m.group(1)))
    else:
        # "<load> [unit] for|x|by|times <reps>"
        m = re.search(rf"{NUM}\s*(?:lbs?|pounds?|kgs?|kilos?|kilograms)?\s*(?:for|x|times|by)\s*{NUM}", t)
        if m:
            result["load"], result["reps"] = float(m.group(1)), int(float(m.group(2)))
        else:
            # "<reps> reps at|with <load>"
            m = re.search(rf"{NUM}\s*reps?\s*(?:at|with|of)\s*{NUM}", t)
            if m:
                result["reps"], result["load"] = int(float(m.group(1))), float(m.group(2))

    have_load = result["load"] is not None or result["same_weight"]
    plausible = (result["reps"] is None or 0 < result["reps"] <= 50) and (result["load"] is None or 0 < result["load"] <= 1500)
    result["confidence"] = 0.95 if (have_load and result["reps"] is not None and plausible) else 0.3
    result["normalised"] = t
    return result
