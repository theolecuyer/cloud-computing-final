import { useState, type FormEvent } from "react"
import { Camera, ChevronRight, Play } from "lucide-react"
import { Link, useNavigate } from "react-router"
import { toast } from "sonner"

import { PageHeader } from "@/app/PageHeader"
import { useCurrentProgram, useExercises, useMe, useStartProgram, useStartWorkout, useTemplates, useUnit } from "@/app/queries"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { ApiError, type ProgramTemplate, type Unit } from "@/lib/api"
import { formatWeight, fromDisplay } from "@/lib/units"

export function TodayPage() {
  const me = useMe()
  const program = useCurrentProgram()

  const firstName = me.data?.display_name?.split(" ")[0]
  const header = <PageHeader title={firstName ? `Hey, ${firstName}` : "Today"} description={todayLabel()} />

  if (me.isPending || program.isPending) {
    return (
      <>
        {header}
        <Skeleton className="h-64 w-full rounded-xl" />
      </>
    )
  }
  if (me.isError || program.isError) {
    const err = (me.error ?? program.error) as ApiError
    return (
      <>
        {header}
        <Alert variant="destructive">
          <AlertTitle>Couldn't load your plan</AlertTitle>
          <AlertDescription>{err.message}</AlertDescription>
        </Alert>
      </>
    )
  }

  return (
    <>
      {header}
      {program.data ? <NextSession /> : <Onboarding />}
      {program.data && <FormCheckCard />}
    </>
  )
}

const FORM_CHECKS = [
  { slug: "squat", name: "Squat", hint: "Depth, knees, stance" },
  { slug: "lunge", name: "Lunge", hint: "Knee over toe, knee angle" },
  { slug: "plank", name: "Plank", hint: "Hips high or sagging" },
  { slug: "bicep-curl", name: "Bicep curl", hint: "Swing, elbows, range" },
]

function FormCheckCard() {
  return (
    <Card className="mt-4">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Camera className="size-4" />
          Form check
        </CardTitle>
        <CardDescription>Record a set with your camera. Pose tracking runs on your phone; video never leaves it.</CardDescription>
      </CardHeader>
      <CardContent className="px-0">
        <ul className="divide-y border-t">
          {FORM_CHECKS.map((f) => (
            <li key={f.slug}>
              <Link to={`/form/${f.slug}`} className="flex items-center gap-3 px-6 py-3 transition-colors hover:bg-muted/50">
                <div className="flex-1">
                  <div className="font-medium">{f.name}</div>
                  <div className="text-sm text-muted-foreground">{f.hint}</div>
                </div>
                <ChevronRight className="size-4 text-muted-foreground" />
              </Link>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}

function todayLabel() {
  return new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })
}

function NextSession() {
  const { data: program } = useCurrentProgram()
  const unit = useUnit()
  const navigate = useNavigate()
  const start = useStartWorkout()
  if (!program) return null

  async function onStart() {
    try {
      const w = await start.mutateAsync()
      navigate(`/workouts/${w.id}`)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          Next: Day {program.next_day}
        </CardTitle>
        <CardDescription>
          {program.name} · session {program.sessions_completed + 1}
        </CardDescription>
      </CardHeader>
      <CardContent className="px-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-6">Exercise</TableHead>
              <TableHead className="text-right">Sets × reps</TableHead>
              <TableHead className="pr-6 text-right">Load</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {program.next_session.map((item) => (
              <TableRow key={item.slug}>
                <TableCell className="pl-6 font-medium">
                  <span className="flex items-center gap-2">
                    {item.name}
                    {item.form_check_supported && (
                      <Badge variant="outline" className="gap-1 font-normal text-muted-foreground">
                        <Camera className="size-3" />
                        Form check
                      </Badge>
                    )}
                  </span>
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {item.sets} × {item.reps}
                </TableCell>
                <TableCell className="pr-6 text-right tabular-nums">{formatWeight(item.load_lb, unit)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
      <CardFooter>
        <Button className="w-full" size="lg" onClick={onStart} disabled={start.isPending}>
          {start.isPending ? <Spinner /> : <Play />}
          Start workout
        </Button>
      </CardFooter>
    </Card>
  )
}

function Onboarding() {
  const templates = useTemplates()
  const exercises = useExercises()
  const unit = useUnit()
  const start = useStartProgram()
  const [loads, setLoads] = useState<Record<string, string>>({})

  const template: ProgramTemplate | undefined = templates.data?.[0]
  const lifts = template ? uniqueLifts(template) : []
  const names = Object.fromEntries((exercises.data ?? []).map((e) => [e.slug, e.name]))
  const complete = lifts.length > 0 && lifts.every((slug) => Number(loads[slug]) >= 0 && loads[slug] !== "" && loads[slug] !== undefined)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!template) return
    const starting_loads_lb = Object.fromEntries(lifts.map((slug) => [slug, fromDisplay(Number(loads[slug]), unit)]))
    try {
      await start.mutateAsync({ template: template.slug, starting_loads_lb })
      toast.success("Program ready. Here's your first session.")
    } catch (err) {
      toast.error((err as Error).message)
    }
  }

  if (templates.isPending || exercises.isPending) return <Skeleton className="h-80 w-full rounded-xl" />
  if (!template) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Set up your program</CardTitle>
        <CardDescription>{template.description}</CardDescription>
      </CardHeader>
      <form onSubmit={onSubmit}>
        <CardContent>
          <FieldGroup>
            <FieldDescription>
              Enter a weight you can lift for 5 clean reps with 2–3 left in the tank. Start light: the program adds weight every session you hit your reps.
            </FieldDescription>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              {lifts.map((slug) => (
                <StartingLoad
                  key={slug}
                  id={slug}
                  label={names[slug] ?? slug}
                  unit={unit}
                  value={loads[slug] ?? ""}
                  onChange={(v) => setLoads((l) => ({ ...l, [slug]: v }))}
                />
              ))}
            </div>
          </FieldGroup>
        </CardContent>
        <CardFooter className="mt-6">
          <Button type="submit" className="w-full" disabled={!complete || start.isPending}>
            {start.isPending && <Spinner />}
            Start {template.name}
          </Button>
        </CardFooter>
      </form>
    </Card>
  )
}

function StartingLoad(props: { id: string; label: string; unit: Unit; value: string; onChange: (v: string) => void }) {
  return (
    <Field>
      <FieldLabel htmlFor={props.id}>{props.label}</FieldLabel>
      <div className="relative">
        <Input
          id={props.id}
          inputMode="decimal"
          type="number"
          min={0}
          step={props.unit === "lb" ? 5 : 2.5}
          required
          value={props.value}
          onChange={(e) => props.onChange(e.target.value)}
          className="pr-10 tabular-nums"
        />
        <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-sm text-muted-foreground">
          {props.unit}
        </span>
      </div>
    </Field>
  )
}

function uniqueLifts(t: ProgramTemplate): string[] {
  const seen: string[] = []
  for (const day of t.definition.rotation) {
    for (const item of t.definition.days[day]) if (!seen.includes(item.exercise)) seen.push(item.exercise)
  }
  return seen
}
