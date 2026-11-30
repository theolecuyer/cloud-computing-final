-- Reference data: exercises + the default program template.

INSERT INTO exercises (slug, name, category, increment_lb, form_check_supported) VALUES
    ('squat',          'Back Squat',      'lower', 10,  true),
    ('deadlift',       'Deadlift',        'lower', 10,  false),
    ('bench',          'Bench Press',     'upper', 5,   false),
    ('ohp',            'Overhead Press',  'upper', 5,   false),
    ('row',            'Barbell Row',     'upper', 5,   false),
    ('lunge',          'Lunge',           'lower', 5,   true),
    ('bicep-curl',     'Bicep Curl',      'upper', 2.5, true),
    ('plank',          'Plank',           'core',  0,   true);

-- Classic A/B full-body linear progression, 3 days/week (A-B-A, B-A-B, ...).
INSERT INTO program_templates (slug, name, description, days_per_week, definition) VALUES (
    'full-body-lp',
    'Full-Body Linear Progression',
    'Three full-body days a week alternating A and B. Add weight every session you hit all reps with good form.',
    3,
    '{
      "rotation": ["A", "B"],
      "days": {
        "A": [
          {"exercise": "squat",  "sets": 3, "reps": 5, "target_rpe": 8},
          {"exercise": "bench",  "sets": 3, "reps": 5, "target_rpe": 8},
          {"exercise": "row",    "sets": 3, "reps": 8, "target_rpe": 8}
        ],
        "B": [
          {"exercise": "squat",    "sets": 3, "reps": 5, "target_rpe": 8},
          {"exercise": "ohp",      "sets": 3, "reps": 5, "target_rpe": 8},
          {"exercise": "deadlift", "sets": 1, "reps": 5, "target_rpe": 8}
        ]
      }
    }'::jsonb
);
