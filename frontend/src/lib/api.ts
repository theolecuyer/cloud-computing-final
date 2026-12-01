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
