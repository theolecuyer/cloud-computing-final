-- FormCoach initial schema. Weights stored canonically in lb (display converts to kg).

CREATE TYPE set_source  AS ENUM ('manual', 'voice', 'form');
CREATE TYPE parser_kind AS ENUM ('rules', 'llm');
CREATE TYPE unit_kind   AS ENUM ('lb', 'kg');

CREATE TABLE users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    cognito_sub   text        NOT NULL UNIQUE,
    email         text        NOT NULL,
    display_name  text,
    unit_pref     unit_kind   NOT NULL DEFAULT 'lb',
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE exercises (
    id                   serial PRIMARY KEY,
    slug                 text    NOT NULL UNIQUE,
    name                 text    NOT NULL,
    category             text    NOT NULL,           -- 'lower' | 'upper' | 'core'
    increment_lb         numeric NOT NULL DEFAULT 5, -- progression step
    form_check_supported boolean NOT NULL DEFAULT false
);

CREATE TABLE program_templates (
    id            serial PRIMARY KEY,
    slug          text    NOT NULL UNIQUE,
    name          text    NOT NULL,
    description   text    NOT NULL,
    days_per_week int     NOT NULL,
    definition    jsonb   NOT NULL
);

CREATE TABLE user_programs (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    template_id int         NOT NULL REFERENCES program_templates(id),
    started_at  timestamptz NOT NULL DEFAULT now(),
    active      boolean     NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX one_active_program_per_user ON user_programs(user_id) WHERE active;

-- Current working load per exercise within a program (what the adapt algorithm moves).
CREATE TABLE prescriptions (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_program_id uuid    NOT NULL REFERENCES user_programs(id) ON DELETE CASCADE,
    exercise_id     int     NOT NULL REFERENCES exercises(id),
    sets            int     NOT NULL,
    reps            int     NOT NULL,
    load_lb         numeric NOT NULL,
    target_rpe      numeric NOT NULL DEFAULT 8,
    missed_streak   int     NOT NULL DEFAULT 0,
    updated_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_program_id, exercise_id)
);

CREATE TABLE workouts (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    user_program_id uuid        REFERENCES user_programs(id) ON DELETE SET NULL,
    session_index   int         NOT NULL DEFAULT 0,
    day_key         text,                       -- template day, e.g. 'A' / 'B'
    idempotency_key text        UNIQUE,
    started_at      timestamptz NOT NULL DEFAULT now(),
    completed_at    timestamptz
);
CREATE INDEX workouts_user_started ON workouts(user_id, started_at DESC);

CREATE TABLE set_logs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workout_id      uuid        NOT NULL REFERENCES workouts(id) ON DELETE CASCADE,
    exercise_id     int         NOT NULL REFERENCES exercises(id),
    set_no          int         NOT NULL,
    load_lb         numeric     NOT NULL,
    reps            int         NOT NULL CHECK (reps >= 0),
    rpe             numeric     CHECK (rpe BETWEEN 1 AND 10),
    source          set_source  NOT NULL DEFAULT 'manual',
    idempotency_key text        UNIQUE,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX set_logs_workout ON set_logs(workout_id);
CREATE INDEX set_logs_exercise_time ON set_logs(exercise_id, created_at);

CREATE TABLE voice_logs (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       uuid        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    set_log_id    uuid        REFERENCES set_logs(id) ON DELETE SET NULL,
    transcript    text        NOT NULL,
    parsed        jsonb,
    parser        parser_kind,
    stt_provider  text        NOT NULL,
    latency_ms    int,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE form_analyses (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       uuid        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    set_log_id    uuid        REFERENCES set_logs(id) ON DELETE SET NULL,
    exercise_id   int         NOT NULL REFERENCES exercises(id),
    model_version text        NOT NULL,
    rep_count     int         NOT NULL,
    summary       jsonb       NOT NULL,
    llm_feedback  text,
    llm_provider  text,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX form_analyses_user_time ON form_analyses(user_id, created_at DESC);

CREATE TABLE form_reps (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    form_analysis_id uuid    NOT NULL REFERENCES form_analyses(id) ON DELETE CASCADE,
    rep_no           int     NOT NULL,
    depth_deg        numeric,
    ecc_ms           int,
    con_ms           int,
    stance_ratio     numeric,
    knee_ratio       numeric,
    labels           text[]  NOT NULL DEFAULT '{}',
    score            numeric
);

CREATE TABLE program_adjustments (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_program_id uuid        NOT NULL REFERENCES user_programs(id) ON DELETE CASCADE,
    workout_id      uuid        NOT NULL REFERENCES workouts(id) ON DELETE CASCADE,
    changes         jsonb       NOT NULL,
    rule_trace      jsonb       NOT NULL,
    explanation     text,
    llm_provider    text,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ai_calls (
    id          bigserial PRIMARY KEY,
    user_id     uuid,
    kind        text        NOT NULL,  -- 'form_cues' | 'program_change' | 'voice_parse' | 'stt'
    provider    text        NOT NULL,
    model       text,
    latency_ms  int,
    tokens_in   int,
    tokens_out  int,
    ok          boolean     NOT NULL,
    error       text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ai_calls_time ON ai_calls(created_at DESC);

CREATE TABLE llm_cache (
    prompt_hash text PRIMARY KEY,
    response    jsonb       NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
