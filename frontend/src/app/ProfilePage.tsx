import { Activity, ChevronRight, LogOut } from "lucide-react"
import { Link, useNavigate } from "react-router"
import { toast } from "sonner"

import { useAuth } from "@/auth/AuthProvider"
import { PageHeader } from "@/app/PageHeader"
import { useMe, useUpdateMe } from "@/app/queries"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Field, FieldContent, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Separator } from "@/components/ui/separator"
import { Skeleton } from "@/components/ui/skeleton"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import type { Unit } from "@/lib/api"
import { signOut } from "@/lib/auth"

export function ProfilePage() {
  const me = useMe()
  const update = useUpdateMe()
  const { claims } = useAuth()
  const navigate = useNavigate()
  const provider = claims?.identities?.[0]?.providerName ?? "Email"

  async function setUnit(unit: string) {
    if (!unit || unit === me.data?.unit_pref) return
    try {
      await update.mutateAsync({ unit_pref: unit as Unit })
      toast.success(`Showing weights in ${unit}.`)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }

  return (
    <>
      <PageHeader title="Profile" />
      <Card>
        <CardHeader>
          <CardTitle>{me.data?.display_name || "Your account"}</CardTitle>
          <CardDescription>
            {claims?.email} · signed in with {provider}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <FieldGroup>
            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel>Units</FieldLabel>
                <FieldDescription>Weights are stored in lb and converted for display.</FieldDescription>
              </FieldContent>
              {me.isPending ? (
                <Skeleton className="h-9 w-24" />
              ) : (
                <ToggleGroup type="single" variant="outline" value={me.data?.unit_pref} onValueChange={setUnit} disabled={update.isPending}>
                  <ToggleGroupItem value="lb" aria-label="Pounds">
                    lb
                  </ToggleGroupItem>
                  <ToggleGroupItem value="kg" aria-label="Kilograms">
                    kg
                  </ToggleGroupItem>
                </ToggleGroup>
              )}
            </Field>
            <Separator />
            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel>Workouts completed</FieldLabel>
              </FieldContent>
              <span className="text-sm tabular-nums">{me.data?.workouts_completed ?? "–"}</span>
            </Field>
          </FieldGroup>
        </CardContent>
      </Card>
      <Button asChild variant="outline" className="mt-6 w-full justify-start md:hidden">
        <Link to="/status">
          <Activity />
          System status
          <ChevronRight className="ml-auto" />
        </Link>
      </Button>
      <Button
        variant="outline"
        className="mt-3 w-full md:hidden"
        onClick={async () => {
          await signOut()
          navigate("/sign-in", { replace: true })
        }}
      >
        <LogOut />
        Sign out
      </Button>
    </>
  )
}
