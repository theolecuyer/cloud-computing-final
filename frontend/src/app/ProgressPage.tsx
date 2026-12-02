import { useState } from "react"
import { ChartLine, Trophy } from "lucide-react"
import { CartesianGrid, Line, LineChart, XAxis, YAxis } from "recharts"

import { PageHeader } from "@/app/PageHeader"
import { useExercises, useProgress, useUnit } from "@/app/queries"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { formatWeight, toDisplay } from "@/lib/units"

const MAIN_LIFTS = ["squat", "bench", "deadlift", "ohp", "row"]

export function ProgressPage() {
  const exercises = useExercises()
  const unit = useUnit()
  const [slug, setSlug] = useState("squat")
  const progress = useProgress(slug)

  const lifts = (exercises.data ?? []).filter((e) => MAIN_LIFTS.includes(e.slug))
  const name = lifts.find((e) => e.slug === slug)?.name ?? slug
  const chartConfig = { e1rm: { label: `Est. 1RM (${unit})`, color: "var(--chart-1)" } } satisfies ChartConfig
  const data = (progress.data?.series ?? []).map((p) => ({
    date: new Date(p.date).toLocaleDateString(undefined, { month: "short", day: "numeric" }),
    e1rm: toDisplay(p.e1rm_lb, unit),
  }))

  return (
    <>
      <PageHeader
        title="Progress"
        action={
          <Select value={slug} onValueChange={setSlug}>
            <SelectTrigger className="w-40" aria-label="Exercise">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {lifts.map((e) => (
                <SelectItem key={e.slug} value={e.slug}>
                  {e.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        }
      />

      {progress.data?.pr && (
        <Card className="mb-4">
          <CardContent className="flex items-center gap-4">
            <div className="flex size-10 items-center justify-center rounded-md bg-muted">
              <Trophy className="size-5" />
            </div>
            <div>
              <div className="text-sm text-muted-foreground">Best estimated 1RM</div>
              <div className="text-xl font-semibold tabular-nums">{formatWeight(progress.data.pr.e1rm_lb, unit)}</div>
            </div>
            <div className="ml-auto text-right text-sm text-muted-foreground tabular-nums">
              {progress.data.pr.top_set.reps} × {formatWeight(progress.data.pr.top_set.load_lb, unit)}
              {progress.data.pr.top_set.rpe != null && ` @ RPE ${progress.data.pr.top_set.rpe}`}
              <div>{new Date(progress.data.pr.date).toLocaleDateString()}</div>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>{name}: estimated 1RM</CardTitle>
          <CardDescription>Best set per session (Epley formula, adjusted for RPE).</CardDescription>
        </CardHeader>
        <CardContent>
          {progress.isPending ? (
            <Skeleton className="h-56 w-full" />
          ) : data.length < 2 ? (
            <Empty>
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <ChartLine />
                </EmptyMedia>
                <EmptyTitle>Not enough data yet</EmptyTitle>
                <EmptyDescription>Log {name.toLowerCase()} in two or more sessions to see a trend.</EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <ChartContainer config={chartConfig} className="h-56 w-full">
              <LineChart data={data} margin={{ left: 4, right: 12, top: 8 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" tickLine={false} axisLine={false} tickMargin={8} />
                <YAxis width={40} tickLine={false} axisLine={false} domain={["dataMin - 10", "dataMax + 10"]} />
                <ChartTooltip content={<ChartTooltipContent />} />
                <Line dataKey="e1rm" type="monotone" stroke="var(--color-e1rm)" strokeWidth={2} dot={{ r: 3 }} />
              </LineChart>
            </ChartContainer>
          )}
        </CardContent>
      </Card>
    </>
  )
}
