import { CircleAlert, CircleCheck, Plus, RotateCcw, Sparkles } from "lucide-react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router"
import { toast } from "sonner"

import { PageHeader } from "@/app/PageHeader"
import { useFormAnalysis, useFormCues, useLogSet, useUnit, useWorkout } from "@/app/queries"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { newIdempotencyKey, type FormRep } from "@/lib/api"
import { formatWeight } from "@/lib/units"

const LABELS: Record<string, string> = {
  correct: "Good",
  shallow: "Shallow",
  knees_caving_in: "Knees caving",
  knees_too_wide: "Knees too wide",
  stance_too_narrow: "Narrow stance",
  stance_too_wide: "Wide stance",
  knee_over_toe: "Knee past toe",
  knee_angle_out_of_range: "Knee angle",
  high_back: "Hips high",
  low_back: "Hips sagging",
  weak_peak_contraction: "Short top",
  loose_upper_arm: "Elbow drift",
  lean_back: "Leaning back",
}

export function FormReportPage() {
  const { analysisId = "" } = useParams()
  const [search] = useSearchParams()
  const workoutId = search.get("workout") ?? ""
  const exercise = search.get("exercise") ?? ""
  const navigate = useNavigate()
  const unit = useUnit()
  const fa = useFormAnalysis(analysisId)
  const cues = useFormCues(analysisId, fa.isSuccess)
  const workout = useWorkout(workoutId)
  const logSet = useLogSet(workoutId)

  if (fa.isPending) return <Skeleton className="h-96 w-full rounded-xl" />
  if (fa.isError) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Couldn't load this form check</AlertTitle>
        <AlertDescription>{fa.error.message}</AlertDescription>
      </Alert>
    )
  }

  const data = fa.data
  const summary = (data.summary as { summary?: typeof data.summary }).summary ?? data.summary // GET nests it
  const quality = data.quality ?? (data.summary as { quality?: typeof data.quality }).quality
  const isPlank = (data.exercise ?? exercise) === "plank"
  const holdS = (summary.hold_s as number | undefined) ?? (data.summary.duration_s as number | undefined)
  const good = data.reps.filter((r) => r.labels.length === 1 && r.labels[0] === "correct").length
  const item = workout.data?.plan.find((p) => p.slug === (data.exercise ?? exercise))
  const canLog = Boolean(workoutId && item && !workout.data?.completed_at && data.rep_count > 0)

  async function logIt() {
    if (!item) return
    try {
      await logSet.mutateAsync({
        key: newIdempotencyKey(),
        body: { exercise: item.slug, load_lb: item.load_lb, reps: data.rep_count, source: "form" },
      })
      toast.success(`Logged ${data.rep_count} × ${formatWeight(item.load_lb, unit)}`)
      navigate(`/workouts/${workoutId}`)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader
        title={isPlank ? "Plank check" : `${data.rep_count} reps analysed`}
        description={isPlank ? `${holdS ?? "–"}s hold` : `${good} of ${data.reps.length} reps looked good`}
      />

      {quality?.low_visibility && (
        <Alert className="mb-4">
          <CircleAlert />
          <AlertTitle>Low camera visibility</AlertTitle>
          <AlertDescription>Parts of your body were hard to see, so some checks may be less reliable. Try more light or step back.</AlertDescription>
        </Alert>
      )}

      <Card className="mb-4">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Sparkles className="size-4" />
            Coach's notes
          </CardTitle>
        </CardHeader>
        <CardContent>
          {cues.isPending ? (
            <div className="flex flex-col gap-2">
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-5/6" />
            </div>
          ) : cues.isError ? (
            <p className="text-sm text-muted-foreground">Coaching notes couldn't load. The rep breakdown below is complete.</p>
          ) : (
            <p className="leading-relaxed">{cues.data.cues}</p>
          )}
        </CardContent>
      </Card>

      {data.reps.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>{isPlank ? "Hold breakdown" : "Rep by rep"}</CardTitle>
            {!isPlank && <CardDescription>Down / up time in seconds; depth is the smallest joint angle reached.</CardDescription>}
          </CardHeader>
          <CardContent className="px-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-6">{isPlank ? "Hold" : "Rep"}</TableHead>
                  {!isPlank && <TableHead className="text-right">Depth</TableHead>}
                  {!isPlank && <TableHead className="text-right">Down / up</TableHead>}
                  <TableHead className="pr-6 text-right">Result</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.reps.map((r) => (
                  <RepRow key={r.rep_no} rep={r} plank={isPlank} />
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      <div className="mt-6 flex flex-col gap-3 sm:flex-row">
        {canLog && item && (
          <Button className="flex-1" onClick={logIt} disabled={logSet.isPending}>
            {logSet.isPending ? <Spinner /> : <Plus />}
            Log {data.rep_count} × {formatWeight(item.load_lb, unit)}
          </Button>
        )}
        <Button asChild variant="outline" className="flex-1">
          <Link to={`/form/${data.exercise ?? exercise}${workoutId ? `?workout=${workoutId}` : ""}`}>
            <RotateCcw />
            Check another set
          </Link>
        </Button>
        {workoutId && (
          <Button asChild variant="ghost" className="flex-1">
            <Link to={`/workouts/${workoutId}`}>Back to workout</Link>
          </Button>
        )}
      </div>
    </>
  )
}

function RepRow({ rep, plank }: { rep: FormRep; plank: boolean }) {
  const ok = rep.labels.length === 1 && rep.labels[0] === "correct"
  const depth = rep.depth_deg ?? (rep.metrics?.min_knee_deg as number | undefined) ?? (rep.metrics?.peak_elbow_deg as number | undefined)
  return (
    <TableRow>
      <TableCell className="pl-6 tabular-nums text-muted-foreground">{plank ? "1" : rep.rep_no}</TableCell>
      {!plank && <TableCell className="text-right tabular-nums">{depth != null ? `${Math.round(Number(depth))}°` : "–"}</TableCell>}
      {!plank && (
        <TableCell className="text-right tabular-nums">
          {(rep.ecc_ms / 1000).toFixed(1)} / {(rep.con_ms / 1000).toFixed(1)}
        </TableCell>
      )}
      <TableCell className="pr-6 text-right">
        <div className="flex flex-wrap justify-end gap-1">
          {ok ? (
            <Badge variant="secondary" className="gap-1 font-normal">
              <CircleCheck />
              Good
            </Badge>
          ) : (
            rep.labels.map((l) => (
              <Badge key={l} variant="outline" className="font-normal">
                {LABELS[l] ?? l}
              </Badge>
            ))
          )}
        </div>
      </TableCell>
    </TableRow>
  )
}
