import type { Unit } from "@/lib/api"

const LB_PER_KG = 2.2046226218

/** Weights are stored in lb; kg is display-only, rounded to the nearest 0.5 kg plate step. */
export function toDisplay(lb: number, unit: Unit): number {
  if (unit === "lb") return Math.round(lb * 10) / 10
  return Math.round((lb / LB_PER_KG) * 2) / 2
}

export function fromDisplay(value: number, unit: Unit): number {
  return unit === "lb" ? value : Math.round(value * LB_PER_KG * 10) / 10
}

export function formatWeight(lb: number, unit: Unit): string {
  const v = toDisplay(lb, unit)
  return `${Number.isInteger(v) ? v : v.toFixed(1)} ${unit}`
}
