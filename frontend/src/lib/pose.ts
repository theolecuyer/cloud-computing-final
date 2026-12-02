/**
 * On-device pose estimation (MediaPipe PoseLandmarker, WASM + GPU/CPU) and a lightweight live
 * rep counter for the HUD. The authoritative analysis runs server-side on the recorded landmarks;
 * video never leaves the device.
 */
import { FilesetResolver, PoseLandmarker, type NormalizedLandmark } from "@mediapipe/tasks-vision"

const MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task"

let landmarker: Promise<PoseLandmarker> | null = null

export function loadPoseLandmarker(): Promise<PoseLandmarker> {
  landmarker ??= (async () => {
    const fileset = await FilesetResolver.forVisionTasks("/mediapipe")
    const options = (delegate: "GPU" | "CPU") => ({
      baseOptions: { modelAssetPath: MODEL_URL, delegate },
      runningMode: "VIDEO" as const,
      numPoses: 1,
      minPoseDetectionConfidence: 0.5,
      minTrackingConfidence: 0.5,
    })
    try {
      return await PoseLandmarker.createFromOptions(fileset, options("GPU"))
    } catch {
      return await PoseLandmarker.createFromOptions(fileset, options("CPU")) // no WebGL2 (some phones)
    }
  })()
  landmarker.catch(() => (landmarker = null))
  return landmarker
}

export type Frame = number[][] // 33 × [x, y, z, visibility]

export function toFrame(lms: NormalizedLandmark[]): Frame {
  const r = (v: number) => Math.round(v * 10000) / 10000
  return lms.map((l) => [r(l.x), r(l.y), r(l.z), r(l.visibility ?? 0)])
}

const IDX = { LS: 11, RS: 12, LE: 13, RE: 14, LW: 15, RW: 16, LH: 23, RH: 24, LK: 25, RK: 26, LA: 27, RA: 28 }

function angle(a: NormalizedLandmark, b: NormalizedLandmark, c: NormalizedLandmark): number {
  const rad = Math.atan2(c.y - b.y, c.x - b.x) - Math.atan2(a.y - b.y, a.x - b.x)
  let deg = Math.abs((rad * 180) / Math.PI)
  if (deg > 180) deg = 360 - deg
  return deg
}

const vis = (...ls: NormalizedLandmark[]) => Math.min(...ls.map((l) => l.visibility ?? 0))

/** Joint angle the HUD tracks for each exercise (better-visible side). */
export function trackedAngle(exercise: string, l: NormalizedLandmark[]): number | null {
  const pick = (left: [number, number, number], right: [number, number, number]) => {
    const [a, b, c] = left.map((i) => l[i])
    const [d, e, f] = right.map((i) => l[i])
    const lv = vis(a, b, c)
    const rv = vis(d, e, f)
    if (Math.max(lv, rv) < 0.5) return null
    return lv >= rv ? angle(a, b, c) : angle(d, e, f)
  }
  if (exercise === "squat" || exercise === "lunge") return pick([IDX.LH, IDX.LK, IDX.LA], [IDX.RH, IDX.RK, IDX.RA])
  if (exercise === "bicep-curl") return pick([IDX.LS, IDX.LE, IDX.LW], [IDX.RS, IDX.RE, IDX.RW])
  return null
}

/** Hysteresis counter: one rep = the tracked angle drops below `low` then rises back above `high`
 * (knee angle closes at the bottom of a squat/lunge; elbow angle closes at the top of a curl). */
export class RepCounter {
  reps = 0
  private phase: "open" | "closed" = "open"
  private readonly low: number
  private readonly high: number

  constructor(exercise: string) {
    ;[this.low, this.high] = exercise === "bicep-curl" ? [90, 120] : [110, 155]
  }

  update(a: number | null): number {
    if (a == null) return this.reps
    if (this.phase === "open" && a < this.low) this.phase = "closed"
    else if (this.phase === "closed" && a > this.high) {
      this.phase = "open"
      this.reps += 1
    }
    return this.reps
  }
}

export const FORM_TIPS: Record<string, { camera: string; cue: string }> = {
  squat: { camera: "Face the camera (or 45°), whole body in frame, phone at hip height.", cue: "Squat as normal; stand tall between reps." },
  lunge: { camera: "Side-on to the camera, whole body in frame.", cue: "Alternate or repeat one leg; return to standing each rep." },
  plank: { camera: "Side-on to the camera, head to heels in frame, phone at floor level.", cue: "Hold for 15–30 seconds." },
  "bicep-curl": { camera: "Face the camera, head to hips in frame.", cue: "Full range: arms straight at the bottom, squeeze at the top." },
}
