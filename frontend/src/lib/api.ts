import { config } from "@/lib/config"
import { getIdToken } from "@/lib/auth"

/** RFC 7807 problem details returned by the API (or API Gateway's own {message}). */
export class ApiError extends Error {
  readonly status: number
  readonly requestId: string | null
  constructor(status: number, message: string, requestId: string | null) {
    super(message)
    this.status = status
    this.requestId = requestId
  }
}

type Options = { body?: unknown; idempotencyKey?: string; signal?: AbortSignal }

export async function api<T>(method: string, path: string, opts: Options = {}): Promise<T> {
  const token = await getIdToken()
  const requestId = crypto.randomUUID()
  const headers: Record<string, string> = { "X-Request-Id": requestId }
  if (token) headers.Authorization = token
  if (opts.body !== undefined) headers["Content-Type"] = "application/json"
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey

  let res: Response
  try {
    res = await fetch(`${config.apiUrl}${path}`, {
      method,
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: opts.signal,
    })
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection.", requestId)
  }

  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const message =
      (data && (data.detail || data.message)) ||
      (res.status === 401 ? "Your session expired. Please sign in again." : `Request failed (${res.status})`)
    throw new ApiError(res.status, message, res.headers.get("x-amzn-requestid") ?? requestId)
  }
  return data as T
}

export const newIdempotencyKey = () => crypto.randomUUID()

// ---------------------------------------------------------------- API types

export type Unit = "lb" | "kg"

export type Me = {
  id: string
  email: string
  display_name: string | null
  unit_pref: Unit
  created_at: string
  workouts_completed: number
  last_workout_at: string | null
  active_program: { id: string; slug: string; name: string; started_at: string } | null
}

export type Exercise = {
  slug: string
  name: string
  category: "lower" | "upper" | "core"
  increment_lb: number
  form_check_supported: boolean
}

export type ProgramTemplate = {
  slug: string
  name: string
  description: string
  days_per_week: number
  definition: {
    rotation: string[]
    days: Record<string, { exercise: string; sets: number; reps: number; target_rpe: number }[]>
  }
}

export type PrescribedItem = {
  slug: string
  name: string
  form_check_supported: boolean
  sets: number
  reps: number
  load_lb: number
  target_rpe: number
}

export type CurrentProgram = {
  id: string
  template: string
  name: string
  started_at: string
  sessions_completed: number
  next_day: string
  next_session: PrescribedItem[]
  prescriptions: PrescribedItem[]
}

export type SetLog = {
  id: string
  exercise: string
  set_no: number
  load_lb: number
  reps: number
  rpe: number | null
  source: "manual" | "voice" | "form"
  created_at: string
  e1rm_lb?: number
}

export type Workout = {
  id: string
  session_index: number
  day_key: string | null
  started_at: string
  completed_at: string | null
  user_program_id: string | null
  plan: PrescribedItem[]
  sets: SetLog[]
}

export type WorkoutSummary = {
  id: string
  day_key: string | null
  started_at: string
  completed_at: string | null
  set_count: number
  volume_lb: number
}

export type Change = {
  exercise: string
  name: string
  rule: "progress" | "small_step" | "rpe_hold" | "form_hold" | "missed_hold" | "missed_deload" | "not_performed"
  label: string
  from_lb: number
  to_lb: number
  delta_lb: number
  inputs: Record<string, unknown>
}

export type Completion = {
  workout_id: string
  adjustment_id: string
  changes: Change[]
  stats: { sets: number; volume_lb: number; reps: number }
}

export type Explanation = {
  explanation: string
  provider: "gemini" | "groq" | "fallback" | string
  model?: string | null
  latency_ms?: number | null
  fallback_used?: boolean
  cached: boolean
}

export type Progress = {
  exercise: string
  series: { workout_id: string; date: string; e1rm_lb: number; top_set: { load_lb: number; reps: number; rpe: number | null } }[]
  pr: Progress["series"][number] | null
}

export type FormRep = {
  rep_no: number
  start_s?: number
  end_s?: number
  ecc_ms: number
  con_ms: number
  labels: string[]
  metrics?: Record<string, number | boolean | string>
  depth_deg?: number | null
  score: number
}

export type FormAnalysis = {
  id: string
  exercise: string
  name?: string
  model_version?: string
  rep_count: number
  duration_s?: number
  inference_ms?: number
  reps: FormRep[]
  summary: { reps_flagged?: number; issues?: Record<string, number>; mean_score?: number | null; hold_s?: number } & Record<string, unknown>
  quality?: { mean_visibility: number; low_visibility: boolean }
}

export type FormCues = { cues: string; provider: string; cached: boolean }

export type VoiceLog = {
  id: string
  transcript: string
  parser: "rules" | "llm"
  stt_provider: string
  stt_ms: number
  total_ms: number
  hedged: boolean
  exercise: string | null
  load_lb: number | null
  reps: number | null
  rpe: number | null
  same_weight: boolean
  confidence: number
}

export type Check = { ok: boolean; latency_ms: number; error?: string; chaos?: string; detail?: unknown }

export type SystemStatus = {
  status: "ok" | "degraded" | "down"
  degraded: string[]
  checks: Record<"database" | "llm" | "speech_to_text" | "form_model", Check>
  llm_providers: Record<string, { ok: boolean; model: string; latency_ms: number; error?: string }>
  chaos: Record<string, string>
  recent_ai_calls_24h: { kind: string; provider: string; calls: number; success_pct: number; p50_ms: number | null }[]
  version: string
}
