import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  ApiError,
  api,
  newIdempotencyKey,
  type Completion,
  type CurrentProgram,
  type Exercise,
  type Explanation,
  type FormAnalysis,
  type FormCues,
  type VoiceLog,
  type Me,
  type Progress,
  type ProgramTemplate,
  type SetLog,
  type SystemStatus,
  type Unit,
  type Workout,
  type WorkoutSummary,
} from "@/lib/api"

export const keys = {
  me: ["me"] as const,
  program: ["program", "current"] as const,
  templates: ["programs", "templates"] as const,
  exercises: ["exercises"] as const,
  workouts: ["workouts"] as const,
  // Single-workout keys use their own prefix so invalidating the list doesn't refetch them.
  workout: (id: string) => ["workout", id] as const,
  adjustment: (id: string) => ["workout", id, "adjustment"] as const,
  explanation: (id: string) => ["workout", id, "explanation"] as const,
  progress: (slug: string) => ["progress", slug] as const,
}

export const useMe = () => useQuery({ queryKey: keys.me, queryFn: () => api<Me>("GET", "/me") })

export const useCurrentProgram = () =>
  useQuery({
    queryKey: keys.program,
    queryFn: async () => {
      try {
        return await api<CurrentProgram>("GET", "/programs/current")
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null // no active program yet
        throw e
      }
    },
  })

export const useTemplates = () =>
  useQuery({ queryKey: keys.templates, queryFn: () => api<ProgramTemplate[]>("GET", "/programs/templates"), staleTime: Infinity })

export const useExercises = () =>
  useQuery({ queryKey: keys.exercises, queryFn: () => api<Exercise[]>("GET", "/exercises"), staleTime: Infinity })

export function useUpdateMe() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { unit_pref?: Unit; display_name?: string }) => api<Me>("PUT", "/me", { body }),
    onSuccess: (me) => qc.setQueryData(keys.me, (old: Me | undefined) => ({ ...old, ...me }) as Me),
  })
}

export function useStartProgram() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { template: string; starting_loads_lb: Record<string, number> }) =>
      api<CurrentProgram>("POST", "/programs", { body }),
    onSuccess: (program) => {
      qc.setQueryData(keys.program, program)
      qc.invalidateQueries({ queryKey: keys.me })
    },
  })
}

export const useUnit = (): Unit => useMe().data?.unit_pref ?? "lb"

// ---------------------------------------------------------------- workouts

export function useStartWorkout() {
  const qc = useQueryClient()
  return useMutation({
    // Server resumes an open session instead of creating a duplicate.
    mutationFn: () => api<Workout>("POST", "/workouts", { idempotencyKey: newIdempotencyKey() }),
    onSuccess: (w) => {
      qc.setQueryData(keys.workout(w.id), w)
      qc.invalidateQueries({ queryKey: keys.workouts })
    },
  })
}

export const useWorkout = (id: string) =>
  useQuery({ queryKey: keys.workout(id), queryFn: () => api<Workout>("GET", `/workouts/${id}`), enabled: Boolean(id) })

export const useWorkouts = () =>
  useQuery({ queryKey: keys.workouts, queryFn: () => api<WorkoutSummary[]>("GET", "/workouts?limit=50") })

type NewSet = { exercise: string; load_lb: number; reps: number; rpe?: number | null; source?: SetLog["source"] }

export function useLogSet(workoutId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ body, key }: { body: NewSet; key: string }) =>
      api<SetLog>("POST", `/workouts/${workoutId}/sets`, { body: dropNull(body), idempotencyKey: key }),
    onSuccess: (set) => {
      qc.setQueryData(keys.workout(workoutId), (w: Workout | undefined) =>
        w && !w.sets.some((s) => s.id === set.id) ? { ...w, sets: [...w.sets, set] } : w,
      )
    },
  })
}

export function useUpdateSet(workoutId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: { load_lb?: number; reps?: number; rpe?: number | null } }) =>
      api<SetLog>("PATCH", `/sets/${id}`, { body: dropNull(body) }),
    onSuccess: (set) =>
      qc.setQueryData(keys.workout(workoutId), (w: Workout | undefined) =>
        w ? { ...w, sets: w.sets.map((s) => (s.id === set.id ? set : s)) } : w,
      ),
  })
}

export function useDeleteSet(workoutId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api<void>("DELETE", `/sets/${id}`),
    onSuccess: (_v, id) =>
      qc.setQueryData(keys.workout(workoutId), (w: Workout | undefined) =>
        w ? { ...w, sets: w.sets.filter((s) => s.id !== id) } : w,
      ),
  })
}

export function useCompleteWorkout(workoutId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api<Completion>("POST", `/workouts/${workoutId}/complete`),
    onSuccess: (c) => {
      qc.setQueryData(keys.adjustment(workoutId), c)
      qc.invalidateQueries({ queryKey: keys.workout(workoutId), exact: true })
      qc.invalidateQueries({ queryKey: keys.workouts })
      qc.invalidateQueries({ queryKey: keys.program })
      qc.invalidateQueries({ queryKey: keys.me })
      qc.invalidateQueries({ queryKey: ["progress"] })
    },
  })
}

export const useAdjustment = (workoutId: string) =>
  useQuery({
    queryKey: keys.adjustment(workoutId),
    queryFn: () => api<Completion & Partial<Explanation>>("GET", `/workouts/${workoutId}/adjustment`),
  })

/** Phase 2: the LLM explanation. POST because the first call generates + stores it. */
export const useExplanation = (workoutId: string, enabled: boolean) =>
  useQuery({
    queryKey: keys.explanation(workoutId),
    queryFn: () => api<Explanation>("POST", `/workouts/${workoutId}/explanation`),
    enabled,
    staleTime: Infinity,
    retry: 1,
  })

export const useProgress = (slug: string) =>
  useQuery({ queryKey: keys.progress(slug), queryFn: () => api<Progress>("GET", `/progress/${slug}`) })

function dropNull<T extends Record<string, unknown>>(o: T): Partial<T> {
  return Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null && v !== undefined)) as Partial<T>
}

// ---------------------------------------------------------------- form check + voice

export function useCreateFormAnalysis() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { exercise: string; fps: number; frames: number[][][] }) =>
      api<FormAnalysis>("POST", "/form-analyses", { body }),
    onSuccess: (fa) => qc.setQueryData(["form", fa.id], fa),
  })
}

/** Reopening a report: GET returns DB rows (summary nested); a fresh POST result is cached under the same key. */
export const useFormAnalysis = (id: string) =>
  useQuery({ queryKey: ["form", id], queryFn: () => api<FormAnalysis>("GET", `/form-analyses/${id}`) })

export const useFormCues = (id: string, enabled: boolean) =>
  useQuery({
    queryKey: ["form", id, "cues"],
    queryFn: () => api<FormCues>("POST", `/form-analyses/${id}/cues`),
    enabled,
    staleTime: Infinity,
    retry: 1,
  })

export const useVoiceLog = () =>
  useMutation({ mutationFn: (body: { audio_b64: string; mime: string }) => api<VoiceLog>("POST", "/voice-logs", { body }) })

// ---------------------------------------------------------------- status + chaos

export const useSystemStatus = () =>
  useQuery({
    queryKey: ["status"],
    queryFn: () => api<SystemStatus>("GET", "/status"),
    refetchInterval: 15_000,
    retry: false,
  })

export function useSetChaos() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: Record<string, "down" | null>) => api<{ chaos: Record<string, string> }>("PUT", "/admin/chaos", { body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["status"] }),
  })
}
