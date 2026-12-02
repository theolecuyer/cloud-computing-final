import { useEffect, useState, type FormEvent, type ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Drawer, DrawerContent, DrawerDescription, DrawerFooter, DrawerHeader, DrawerTitle } from "@/components/ui/drawer"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useIsMobile } from "@/hooks/use-mobile"
import type { Unit } from "@/lib/api"
import { fromDisplay, toDisplay } from "@/lib/units"

export type SetValues = { load_lb: number; reps: number; rpe: number | null }

const RPE_OPTIONS = ["6", "7", "7.5", "8", "8.5", "9", "9.5", "10"]

/** Responsive editor: bottom sheet on phones, dialog on desktop. */
export function SetEditor(props: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  unit: Unit
  initial: SetValues
  submitLabel: string
  busy?: boolean
  onSubmit: (values: SetValues) => void
}) {
  const isMobile = useIsMobile()
  const [load, setLoad] = useState("")
  const [reps, setReps] = useState("")
  const [rpe, setRpe] = useState("")

  useEffect(() => {
    if (props.open) {
      setLoad(String(toDisplay(props.initial.load_lb, props.unit)))
      setReps(String(props.initial.reps))
      setRpe(props.initial.rpe == null ? "" : String(props.initial.rpe))
    }
  }, [props.open, props.initial, props.unit])

  const loadNum = Number(load)
  const repsNum = Number(reps)
  const valid = load !== "" && loadNum >= 0 && Number.isInteger(repsNum) && repsNum >= 0 && repsNum <= 100

  function submit(e: FormEvent) {
    e.preventDefault()
    if (!valid) return
    props.onSubmit({ load_lb: fromDisplay(loadNum, props.unit), reps: repsNum, rpe: rpe ? Number(rpe) : null })
  }

  const form = (footer: (children: ReactNode) => ReactNode) => (
    <form onSubmit={submit} className="contents">
      <FieldGroup className="px-4 md:px-0">
        <div className="grid grid-cols-2 gap-4">
          <Field>
            <FieldLabel htmlFor="set-load">Weight ({props.unit})</FieldLabel>
            <Input id="set-load" type="number" inputMode="decimal" min={0} step="any" value={load}
              onChange={(e) => setLoad(e.target.value)} className="text-lg tabular-nums" />
          </Field>
          <Field>
            <FieldLabel htmlFor="set-reps">Reps</FieldLabel>
            <Input id="set-reps" type="number" inputMode="numeric" min={0} max={100} step={1} value={reps}
              onChange={(e) => setReps(e.target.value)} className="text-lg tabular-nums" />
          </Field>
        </div>
        <Field>
          <FieldLabel>Effort (RPE)</FieldLabel>
          <ToggleGroup type="single" variant="outline" value={rpe} onValueChange={setRpe} className="flex w-full flex-wrap">
            {RPE_OPTIONS.map((v) => (
              <ToggleGroupItem key={v} value={v} className="flex-1 tabular-nums" aria-label={`RPE ${v}`}>
                {v}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <FieldDescription>Optional. 10 = nothing left, 8 = two more reps in the tank.</FieldDescription>
        </Field>
      </FieldGroup>
      {footer(
        <Button type="submit" className="w-full md:w-auto" disabled={!valid || props.busy}>
          {props.busy && <Spinner />}
          {props.submitLabel}
        </Button>,
      )}
    </form>
  )

  if (isMobile) {
    return (
      <Drawer open={props.open} onOpenChange={props.onOpenChange}>
        <DrawerContent>
          <DrawerHeader className="text-left">
            <DrawerTitle>{props.title}</DrawerTitle>
            {props.description && <DrawerDescription>{props.description}</DrawerDescription>}
          </DrawerHeader>
          {form((btn) => <DrawerFooter className="pt-6">{btn}</DrawerFooter>)}
        </DrawerContent>
      </Drawer>
    )
  }
  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{props.title}</DialogTitle>
          {props.description && <DialogDescription>{props.description}</DialogDescription>}
        </DialogHeader>
        {form((btn) => <DialogFooter className="pt-2">{btn}</DialogFooter>)}
      </DialogContent>
    </Dialog>
  )
}
