import { useMemo, useState } from "react"
import { Camera, Check, EllipsisVertical, Pencil, Plus, Trash2 } from "lucide-react"
import { Link, useNavigate, useParams } from "react-router"
import { toast } from "sonner"

import { PageHeader } from "@/app/PageHeader"
import { useCompleteWorkout, useDeleteSet, useLogSet, useUnit, useUpdateSet, useWorkout } from "@/app/queries"
import { SetEditor, type SetValues } from "@/app/workout/SetEditor"
import { VoiceButton } from "@/app/workout/VoiceButton"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { newIdempotencyKey, type PrescribedItem, type SetLog, type Unit, type VoiceLog } from "@/lib/api"
import { formatWeight } from "@/lib/units"

type EditorState =
  | { mode: "new"; item: PrescribedItem }
  | { mode: "edit"; item: PrescribedItem; set: SetLog }
  | { mode: "voice"; item: PrescribedItem; voice: VoiceLog; initial: SetValues }
  | null

export function WorkoutPage() {
  const { workoutId = "" } = useParams()
  const navigate = useNavigate()
  const workout = useWorkout(workoutId)
  const unit = useUnit()
  const logSet = useLogSet(workoutId)
  const updateSet = useUpdateSet(workoutId)
  const deleteSet = useDeleteSet(workoutId)
  const complete = useCompleteWorkout(workoutId)
  const [editor, setEditor] = useState<EditorState>(null)
  const [confirmFinish, setConfirmFinish] = useState(false)

  const setsByExercise = useMemo(() => {
    const m: Record<string, SetLog[]> = {}
    for (const s of workout.data?.sets ?? []) (m[s.exercise] ??= []).push(s)
    return m
  }, [workout.data])

  if (workout.isPending) return <Skeleton className="h-96 w-full rounded-xl" />
  if (workout.isError) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Couldn't load this workout</AlertTitle>
        <AlertDescription>{workout.error.message}</AlertDescription>
      </Alert>
    )
  }

  const w = workout.data
  const readOnly = w.completed_at !== null
  const targetSets = w.plan.reduce((n, i) => n + i.sets, 0)
  const doneSets = w.plan.reduce((n, i) => n + Math.min(countHit(setsByExercise[i.slug], i), i.sets), 0)

  async function log(item: PrescribedItem, values: SetValues, source: SetLog["source"] = "manual") {
    try {
      await logSet.mutateAsync({ key: newIdempotencyKey(), body: { exercise: item.slug, ...values, source } })
      setEditor(null)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  /** Voice result → pre-filled editor; nothing is saved until the lifter confirms. */
  function onVoice(cardItem: PrescribedItem, v: VoiceLog) {
    const item = w.plan.find((p) => p.slug === v.exercise) ?? cardItem
    const last = setsByExercise[item.slug]?.at(-1)
    const load = v.load_lb ?? (v.same_weight && last ? last.load_lb : item.load_lb)
    setEditor({ mode: "voice", item, voice: v, initial: { load_lb: load, reps: v.reps ?? item.reps, rpe: v.rpe } })
  }

  async function saveEdit(set: SetLog, values: SetValues) {
    try {
      await updateSet.mutateAsync({ id: set.id, body: values })
      setEditor(null)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function remove(set: SetLog) {
    try {
      await deleteSet.mutateAsync(set.id)
      toast("Set deleted")
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  async function finish() {
    try {
      await complete.mutateAsync()
      navigate(`/workouts/${workoutId}/summary`, { replace: true })
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader
        title={`Day ${w.day_key ?? "–"}`}
        description={new Date(w.started_at).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" })}
        action={readOnly ? <Badge variant="secondary">Completed</Badge> : undefined}
      />

      {!readOnly && (
        <div className="mb-6 flex items-center gap-3">
          <Progress value={targetSets ? (doneSets / targetSets) * 100 : 0} className="h-2" />
          <span className="shrink-0 text-sm text-muted-foreground tabular-nums">
            {doneSets}/{targetSets} sets
          </span>
        </div>
      )}

      <div className="flex flex-col gap-4">
        {w.plan.map((item) => (
          <ExerciseCard
            key={item.slug}
            item={item}
            sets={setsByExercise[item.slug] ?? []}
            unit={unit}
            readOnly={readOnly}
            busy={logSet.isPending}
            onQuickLog={() => log(item, { load_lb: item.load_lb, reps: item.reps, rpe: null })}
            onCustom={() => setEditor({ mode: "new", item })}
            onEdit={(set) => setEditor({ mode: "edit", item, set })}
            onVoice={(v) => onVoice(item, v)}
            workoutId={workoutId}
            onDelete={remove}
          />
        ))}
      </div>

      {readOnly ? (
        <Button asChild variant="outline" className="mt-6 w-full">
          <Link to={`/workouts/${workoutId}/summary`}>View summary</Link>
        </Button>
      ) : (
        <Button className="mt-6 w-full" size="lg" onClick={() => (doneSets < targetSets ? setConfirmFinish(true) : finish())} disabled={complete.isPending}>
          {complete.isPending ? <Spinner /> : <Check />}
          Finish workout
        </Button>
      )}

      <SetEditor
        open={editor !== null}
        onOpenChange={(o) => !o && setEditor(null)}
        title={editor?.mode === "edit" ? `Edit set ${editor.set.set_no}` : `Log ${editor?.item.name ?? ""}`}
        description={
          editor?.mode === "voice"
            ? `Heard: “${editor.voice.transcript}”`
            : editor
              ? `Target ${editor.item.sets} × ${editor.item.reps} @ ${formatWeight(editor.item.load_lb, unit)}`
              : undefined
        }
        unit={unit}
        initial={
          editor?.mode === "edit"
            ? { load_lb: editor.set.load_lb, reps: editor.set.reps, rpe: editor.set.rpe }
            : editor?.mode === "voice"
              ? editor.initial
              : { load_lb: editor?.item.load_lb ?? 0, reps: editor?.item.reps ?? 5, rpe: null }
        }
        submitLabel={editor?.mode === "edit" ? "Save" : "Log set"}
        busy={logSet.isPending || updateSet.isPending}
        onSubmit={(v) =>
          editor?.mode === "edit" ? saveEdit(editor.set, v) : editor && log(editor.item, v, editor.mode === "voice" ? "voice" : "manual")
        }
      />

      <AlertDialog open={confirmFinish} onOpenChange={setConfirmFinish}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Finish with {targetSets - doneSets} sets to go?</AlertDialogTitle>
            <AlertDialogDescription>
              Lifts where you missed reps will hold their weight next session. Skipped lifts stay the same.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep going</AlertDialogCancel>
            <AlertDialogAction onClick={finish}>Finish anyway</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

function countHit(sets: SetLog[] | undefined, item: PrescribedItem) {
  return (sets ?? []).filter((s) => s.reps >= item.reps && s.load_lb >= item.load_lb * 0.9).length
}

function ExerciseCard(props: {
  item: PrescribedItem
  sets: SetLog[]
  unit: Unit
  readOnly: boolean
  busy: boolean
  onQuickLog: () => void
  onCustom: () => void
  onEdit: (s: SetLog) => void
  onDelete: (s: SetLog) => void
  onVoice: (v: VoiceLog) => void
  workoutId: string
}) {
  const { item, sets, unit } = props
  const hit = countHit(sets, item)
  const done = hit >= item.sets

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {item.name}
          {done && <Check className="size-4 text-muted-foreground" aria-label="Done" />}
        </CardTitle>
        <CardDescription className="tabular-nums">
          {item.sets} × {item.reps} @ {formatWeight(item.load_lb, unit)}
        </CardDescription>
        {item.form_check_supported && !props.readOnly && (
          <CardAction>
            <Button asChild variant="outline" size="sm">
              <Link to={`/form/${item.slug}?workout=${props.workoutId}`}>
                <Camera />
                Form check
              </Link>
            </Button>
          </CardAction>
        )}
      </CardHeader>

      {sets.length > 0 && (
        <CardContent className="px-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-12 pl-6">Set</TableHead>
                <TableHead className="text-right">Weight</TableHead>
                <TableHead className="text-right">Reps</TableHead>
                <TableHead className="text-right">RPE</TableHead>
                <TableHead className="w-12 pr-4" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {sets.map((s) => (
                <TableRow key={s.id}>
                  <TableCell className="pl-6 text-muted-foreground tabular-nums">{s.set_no}</TableCell>
                  <TableCell className="text-right tabular-nums">{formatWeight(s.load_lb, unit)}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {s.reps}
                    {s.reps < item.reps && <span className="text-muted-foreground"> / {item.reps}</span>}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{s.rpe ?? "–"}</TableCell>
                  <TableCell className="pr-4 text-right">
                    {s.source !== "manual" && (
                      <Badge variant="secondary" className="mr-1 px-1.5 font-normal capitalize">
                        {s.source}
                      </Badge>
                    )}
                    {!props.readOnly && (
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button variant="ghost" size="icon" className="size-7" aria-label={`Set ${s.set_no} options`}>
                            <EllipsisVertical />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onSelect={() => props.onEdit(s)}>
                            <Pencil />
                            Edit
                          </DropdownMenuItem>
                          <DropdownMenuItem variant="destructive" onSelect={() => props.onDelete(s)}>
                            <Trash2 />
                            Delete
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      )}

      {!props.readOnly && (
        <CardFooter className="gap-2">
          <Button className="flex-1 tabular-nums" variant={done ? "outline" : "default"} onClick={props.onQuickLog} disabled={props.busy}>
            <Plus />
            {item.reps} × {formatWeight(item.load_lb, unit)}
          </Button>
          <Button variant="outline" onClick={props.onCustom}>
            Custom
          </Button>
          <VoiceButton onResult={props.onVoice} disabled={props.busy} />
        </CardFooter>
      )}
    </Card>
  )
}
