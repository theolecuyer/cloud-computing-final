import { ArrowRight, Minus, Sparkles, TrendingDown, TrendingUp } from "lucide-react"
import { Link, useParams } from "react-router"

import { PageHeader } from "@/app/PageHeader"
import { useAdjustment, useExplanation, useUnit } from "@/app/queries"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import type { Change, Unit } from "@/lib/api"
import { formatWeight } from "@/lib/units"

const PROVIDER_LABEL: Record<string, string> = {
  gemini: "Written by Gemini",
  groq: "Written by backup AI (Groq)",
  fallback: "AI unavailable: rule-based summary",
}

export function SummaryPage() {
  const { workoutId = "" } = useParams()
  const unit = useUnit()
  const adjustment = useAdjustment(workoutId)
  // Phase 2 starts as soon as phase 1 (the rules) has rendered.
  const explanation = useExplanation(workoutId, adjustment.isSuccess)

  if (adjustment.isPending) return <Skeleton className="h-96 w-full rounded-xl" />
  if (adjustment.isError) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Couldn't load the summary</AlertTitle>
        <AlertDescription>{adjustment.error.message}</AlertDescription>
      </Alert>
    )
  }

  const { changes, stats } = adjustment.data
  const performed = changes.filter((c) => c.rule !== "not_performed")

  return (
    <>
      <PageHeader title="Workout complete" description="Here's what changes for next time." />

      <div className="mb-4 grid grid-cols-3 gap-3">
        <Stat label="Sets" value={String(stats.sets)} />
        <Stat label="Reps" value={String(stats.reps)} />
        <Stat label="Volume" value={formatWeight(stats.volume_lb, unit)} />
      </div>

      <Card className="mb-4">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Sparkles className="size-4" />
            Why your plan changed
          </CardTitle>
          {explanation.data && (
            <CardDescription>{PROVIDER_LABEL[explanation.data.provider] ?? `Written by ${explanation.data.provider}`}</CardDescription>
          )}
        </CardHeader>
        <CardContent>
          {explanation.isPending ? (
            <div className="flex flex-col gap-2">
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-11/12" />
              <Skeleton className="h-4 w-3/4" />
            </div>
          ) : explanation.isError ? (
            <p className="text-sm text-muted-foreground">The explanation couldn't load. Your plan below is already updated.</p>
          ) : (
            <p className="leading-relaxed">{explanation.data.explanation}</p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Next session</CardTitle>
          <CardDescription>
            {performed.length} of {changes.length} lifts performed
          </CardDescription>
        </CardHeader>
        <CardContent className="px-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="pl-6">Lift</TableHead>
                <TableHead className="text-right">Weight</TableHead>
                <TableHead className="pr-6 text-right">Decision</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {changes.map((c) => (
                <TableRow key={c.exercise}>
                  <TableCell className="pl-6 font-medium">{c.name}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    <WeightChange change={c} unit={unit} />
                  </TableCell>
                  <TableCell className="pr-6 text-right">
                    <Badge variant={c.delta_lb > 0 ? "default" : c.delta_lb < 0 ? "destructive" : "secondary"} className="gap-1 font-normal">
                      {c.delta_lb > 0 ? <TrendingUp /> : c.delta_lb < 0 ? <TrendingDown /> : <Minus />}
                      {c.label}
                    </Badge>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <div className="mt-6 grid grid-cols-2 gap-3">
        <Button asChild variant="outline">
          <Link to={`/workouts/${workoutId}`}>View sets</Link>
        </Button>
        <Button asChild>
          <Link to="/">Done</Link>
        </Button>
      </div>
    </>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <Card className="gap-1 py-4">
      <CardContent className="px-4">
        <div className="text-xs text-muted-foreground">{label}</div>
        <div className="text-lg font-semibold tabular-nums">{value}</div>
      </CardContent>
    </Card>
  )
}

function WeightChange({ change, unit }: { change: Change; unit: Unit }) {
  if (change.delta_lb === 0) return <>{formatWeight(change.to_lb, unit)}</>
  return (
    <span className="inline-flex items-center gap-1">
      <span className="text-muted-foreground">{formatWeight(change.from_lb, unit)}</span>
      <ArrowRight className="size-3 text-muted-foreground" />
      {formatWeight(change.to_lb, unit)}
    </span>
  )
}
