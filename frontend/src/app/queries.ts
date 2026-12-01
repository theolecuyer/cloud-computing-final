import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { ApiError, api, type CurrentProgram, type Exercise, type Me, type ProgramTemplate, type Unit } from "@/lib/api"

export const keys = {
  me: ["me"] as const,
  program: ["program", "current"] as const,
  templates: ["programs", "templates"] as const,
  exercises: ["exercises"] as const,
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
