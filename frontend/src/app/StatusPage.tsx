import { Activity, CircleCheck, CircleX, FlaskConical, RefreshCw } from "lucide-react"
import { toast } from "sonner"

import { isAdmin, useAuth } from "@/auth/AuthProvider"
import { PageHeader } from "@/app/PageHeader"
import { useSetChaos, useSystemStatus } from "@/app/queries"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Field, FieldContent, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Separator } from "@/components/ui/separator"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import type { Check } from "@/lib/api"

const CHECKS: { key: "database" | "form_model" | "speech_to_text" | "llm"; label: string; what: string }[] = [
  { key: "database", label: "Database", what: "RDS PostgreSQL via RDS Proxy" },
  { key: "form_model", label: "Form model", what: "HF Exercise-Correction (ONNX) on Lambda" },
  { key: "speech_to_text", label: "Speech to text", what: "Self-hosted Whisper tiny.en on Lambda" },
  { key: "llm", label: "LLM gateway", what: "Lambda routing to Gemini / Groq" },
]

const CHAOS: { key: string; label: string; effect: string }[] = [
  { key: "gemini", label: "Gemini down", effect: "Coach's notes fall back to Groq, then rule-based text." },
  { key: "groq", label: "Groq down", effect: "Removes the backup LLM and the speech-to-text hedge." },
  { key: "stt", label: "Self-hosted STT down", effect: "Voice logging falls back to Groq Whisper." },
]

const KIND_LABEL: Record<string, string> = {
  stt: "Speech to text",
  program_change: "Coach's notes (workout)",
  form_cues: "Coach's notes (form)",
  voice_parse: "Voice parsing",
}

export function StatusPage() {
  const status = useSystemStatus()
  const setChaos = useSetChaos()
  const { claims } = useAuth()
  const admin = isAdmin(claims)

  async function toggle(key: string, down: boolean) {
    try {
      await setChaos.mutateAsync({ [key]: down ? "down" : null })
      toast(down ? `Simulating: ${key} unavailable` : `${key} restored`)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  const s = status.data
  return (
    <>
      <PageHeader
        title="System status"
        description="Live checks of every backend dependency, refreshed every 15 seconds."
        action={
          <Button variant="outline" size="icon" aria-label="Refresh" onClick={() => status.refetch()} disabled={status.isFetching}>
            <RefreshCw className={status.isFetching ? "animate-spin" : undefined} />
          </Button>
        }
      />

      {status.isPending ? (
        <Skeleton className="h-72 w-full rounded-xl" />
      ) : status.isError ? (
        <Alert variant="destructive">
          <AlertTitle>Status check failed</AlertTitle>
          <AlertDescription>{status.error.message}</AlertDescription>
        </Alert>
      ) : (
        s && (
          <div className="flex flex-col gap-4">
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Activity className="size-4" />
                  Overall
                  <Badge variant={s.status === "ok" ? "secondary" : s.status === "degraded" ? "outline" : "destructive"} className="ml-1 capitalize">
                    {s.status}
                  </Badge>
                </CardTitle>
                {s.degraded.length > 0 && (
                  <CardDescription>Degraded: {s.degraded.join(", ")}. Fallbacks keep the app working.</CardDescription>
                )}
              </CardHeader>
              <CardContent className="px-0">
                <Table>
                  <TableBody>
                    {CHECKS.map((c) => (
                      <CheckRow key={c.key} label={c.label} what={c.what} check={s.checks[c.key]} />
                    ))}
                    {Object.entries(s.llm_providers).map(([name, p]) => (
                      <CheckRow
                        key={name}
                        label={name === "gemini" ? "Gemini" : name === "groq" ? "Groq" : name}
                        what={p.model}
                        check={{ ok: p.ok, latency_ms: p.latency_ms, error: p.error }}
                        indent
                      />
                    ))}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>

            {s.recent_ai_calls_24h.length > 0 && (
              <Card>
                <CardHeader>
                  <CardTitle>AI calls, last 24 hours</CardTitle>
                </CardHeader>
                <CardContent className="px-0">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead className="pl-6">Feature</TableHead>
                        <TableHead>Provider</TableHead>
                        <TableHead className="text-right">Calls</TableHead>
                        <TableHead className="text-right">Success</TableHead>
                        <TableHead className="pr-6 text-right">p50</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {s.recent_ai_calls_24h.map((r) => (
                        <TableRow key={`${r.kind}-${r.provider}`}>
                          <TableCell className="pl-6">{KIND_LABEL[r.kind] ?? r.kind}</TableCell>
                          <TableCell className="capitalize">{r.provider}</TableCell>
                          <TableCell className="text-right tabular-nums">{r.calls}</TableCell>
                          <TableCell className="text-right tabular-nums">{r.success_pct}%</TableCell>
                          <TableCell className="pr-6 text-right tabular-nums">{r.p50_ms != null ? `${Math.round(r.p50_ms)} ms` : "–"}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </CardContent>
              </Card>
            )}

            {admin && (
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <FlaskConical className="size-4" />
                    Failure injection
                  </CardTitle>
                  <CardDescription>Admin only. Simulates an outage so you can watch the fallbacks take over.</CardDescription>
                </CardHeader>
                <CardContent>
                  <FieldGroup>
                    {CHAOS.map((c, i) => (
                      <div key={c.key} className="contents">
                        {i > 0 && <Separator />}
                        <Field orientation="horizontal">
                          <FieldContent>
                            <FieldLabel htmlFor={`chaos-${c.key}`}>{c.label}</FieldLabel>
                            <FieldDescription>{c.effect}</FieldDescription>
                          </FieldContent>
                          <Switch
                            id={`chaos-${c.key}`}
                            checked={s.chaos[c.key] === "down"}
                            disabled={setChaos.isPending}
                            onCheckedChange={(v) => toggle(c.key, v)}
                          />
                        </Field>
                      </div>
                    ))}
                  </FieldGroup>
                </CardContent>
              </Card>
            )}
          </div>
        )
      )}
    </>
  )
}

function CheckRow({ label, what, check, indent }: { label: string; what: string; check: Check; indent?: boolean }) {
  return (
    <TableRow>
      <TableCell className={indent ? "pl-10" : "pl-6"}>
        <div className="flex items-center gap-2 font-medium">
          {check.ok ? <CircleCheck className="size-4 text-emerald-600" /> : <CircleX className="size-4 text-destructive" />}
          {label}
        </div>
        <div className="text-sm text-muted-foreground">{check.ok ? what : (check.error ?? "failing")}</div>
      </TableCell>
      <TableCell className="pr-6 text-right align-top text-sm text-muted-foreground tabular-nums">{check.latency_ms} ms</TableCell>
    </TableRow>
  )
}
