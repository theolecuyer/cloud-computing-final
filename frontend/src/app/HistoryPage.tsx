import { ChevronRight, History } from "lucide-react"
import { Link } from "react-router"

import { PageHeader } from "@/app/PageHeader"
import { useUnit, useWorkouts } from "@/app/queries"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Card } from "@/components/ui/card"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty"
import { Skeleton } from "@/components/ui/skeleton"
import { formatWeight } from "@/lib/units"

export function HistoryPage() {
  const workouts = useWorkouts()
  const unit = useUnit()

  return (
    <>
      <PageHeader title="History" />
      {workouts.isPending ? (
        <div className="flex flex-col gap-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-16 w-full rounded-xl" />
          ))}
        </div>
      ) : workouts.isError ? (
        <Alert variant="destructive">
          <AlertDescription>{workouts.error.message}</AlertDescription>
        </Alert>
      ) : workouts.data.length === 0 ? (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <History />
            </EmptyMedia>
            <EmptyTitle>No workouts yet</EmptyTitle>
            <EmptyDescription>Finished sessions show up here with their volume and plan changes.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <Card className="gap-0 py-0">
          <ul className="divide-y">
            {workouts.data.map((w) => (
              <li key={w.id}>
                <Link
                  to={w.completed_at ? `/workouts/${w.id}/summary` : `/workouts/${w.id}`}
                  className="flex items-center gap-4 px-4 py-3 transition-colors hover:bg-muted/50"
                >
                  <div className="flex size-10 shrink-0 items-center justify-center rounded-md border text-sm font-semibold">
                    {w.day_key ?? "–"}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">
                      {new Date(w.started_at).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}
                    </div>
                    <div className="text-sm text-muted-foreground tabular-nums">
                      {w.set_count} sets · {formatWeight(w.volume_lb, unit)}
                    </div>
                  </div>
                  {!w.completed_at && <Badge variant="outline">In progress</Badge>}
                  <ChevronRight className="size-4 text-muted-foreground" />
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  )
}
