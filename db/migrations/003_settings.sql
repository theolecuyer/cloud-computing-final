-- Runtime switches readable by every core Lambda (e.g. chaos/failure injection for the demo).
CREATE TABLE app_settings (
    key        text PRIMARY KEY,
    value      jsonb       NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid
);

INSERT INTO app_settings (key, value) VALUES ('chaos', '{}'::jsonb);

-- One adjustment per completed workout (makes "complete" idempotent).
CREATE UNIQUE INDEX program_adjustments_workout ON program_adjustments(workout_id);
