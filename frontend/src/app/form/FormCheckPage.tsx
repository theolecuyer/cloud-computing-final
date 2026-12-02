import { useCallback, useEffect, useRef, useState } from "react"
import { DrawingUtils, PoseLandmarker } from "@mediapipe/tasks-vision"
import { Camera, CircleStop, FileVideo, RefreshCw, ShieldCheck } from "lucide-react"
import { useNavigate, useParams, useSearchParams } from "react-router"
import { toast } from "sonner"

import { PageHeader } from "@/app/PageHeader"
import { useCreateFormAnalysis, useExercises } from "@/app/queries"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Spinner } from "@/components/ui/spinner"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { FORM_TIPS, RepCounter, loadPoseLandmarker, toFrame, trackedAngle, type Frame } from "@/lib/pose"
import { cn } from "@/lib/utils"

const SAMPLE_FPS = 15
const MAX_SECONDS = 90

type Status = "loading" | "ready" | "recording" | "processing" | "uploading" | "error"

export function FormCheckPage() {
  const { exercise = "squat" } = useParams()
  const [search] = useSearchParams()
  const workoutId = search.get("workout")
  const navigate = useNavigate()
  const exercises = useExercises()
  const create = useCreateFormAnalysis()
  const name = exercises.data?.find((e) => e.slug === exercise)?.name ?? exercise
  const tips = FORM_TIPS[exercise]

  const videoRef = useRef<HTMLVideoElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const landmarkerRef = useRef<PoseLandmarker | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const framesRef = useRef<Frame[]>([])
  const counterRef = useRef(new RepCounter(exercise))
  const lastSampleRef = useRef(0)
  const startedAtRef = useRef(0)
  const rafRef = useRef(0)
  const recordingRef = useRef(false)

  const [source, setSource] = useState<"camera" | "upload">("camera")
  const [facing, setFacing] = useState<"user" | "environment">("environment")
  const [status, setStatus] = useState<Status>("loading")
  const [error, setError] = useState<string | null>(null)
  const [reps, setReps] = useState(0)
  const [seconds, setSeconds] = useState(0)
  const [posed, setPosed] = useState(false)

  // ---- pose loop: draw skeleton every frame, sample landmarks at 15 fps while recording
  const loop = useCallback(() => {
    const video = videoRef.current
    const canvas = canvasRef.current
    const lm = landmarkerRef.current
    if (!video || !canvas || !lm || video.readyState < 2) {
      rafRef.current = requestAnimationFrame(loop)
      return
    }
    if (canvas.width !== video.videoWidth) {
      canvas.width = video.videoWidth
      canvas.height = video.videoHeight
    }
    const now = performance.now()
    const result = lm.detectForVideo(video, now)
    const ctx = canvas.getContext("2d")!
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    const pose = result.landmarks[0]
    setPosed(Boolean(pose))
    if (pose) {
      const draw = new DrawingUtils(ctx)
      draw.drawConnectors(pose, PoseLandmarker.POSE_CONNECTIONS, { color: "rgba(255,255,255,0.85)", lineWidth: 3 })
      draw.drawLandmarks(pose, { color: "#ffffff", fillColor: "#16a34a", radius: 3, lineWidth: 1 })
    }
    if (recordingRef.current) {
      if (pose && now - lastSampleRef.current >= 1000 / SAMPLE_FPS - 2) {
        lastSampleRef.current = now
        framesRef.current.push(toFrame(pose))
        setReps(counterRef.current.update(trackedAngle(exercise, pose)))
      }
      const elapsed = (now - startedAtRef.current) / 1000
      setSeconds(Math.floor(elapsed))
      if (elapsed >= MAX_SECONDS) void stop()
    }
    rafRef.current = requestAnimationFrame(loop)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exercise])

  // ---- set-up: model + camera
  useEffect(() => {
    let cancelled = false
    setStatus("loading")
    setError(null)
    ;(async () => {
      try {
        landmarkerRef.current = await loadPoseLandmarker()
        if (source === "camera") {
          const stream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: facing, width: { ideal: 640 }, height: { ideal: 480 } },
            audio: false,
          })
          if (cancelled) return stream.getTracks().forEach((t) => t.stop())
          streamRef.current = stream
          const v = videoRef.current!
          v.srcObject = stream
          await v.play()
        }
        if (!cancelled) {
          setStatus("ready")
          rafRef.current = requestAnimationFrame(loop)
        }
      } catch (e) {
        const msg = (e as Error).name === "NotAllowedError" ? "Camera permission was denied. Allow camera access in your browser settings, or upload a video instead." : (e as Error).message
        if (!cancelled) {
          setError(msg)
          setStatus("error")
        }
      }
    })()
    return () => {
      cancelled = true
      cancelAnimationFrame(rafRef.current)
      streamRef.current?.getTracks().forEach((t) => t.stop())
      streamRef.current = null
    }
  }, [source, facing, loop])

  function begin() {
    framesRef.current = []
    counterRef.current = new RepCounter(exercise)
    setReps(0)
    setSeconds(0)
    startedAtRef.current = performance.now()
    lastSampleRef.current = 0
    recordingRef.current = true
    setStatus("recording")
  }

  async function stop() {
    if (!recordingRef.current) return
    recordingRef.current = false
    const frames = framesRef.current
    if (frames.length < SAMPLE_FPS * 2) {
      setStatus("ready")
      toast.error("Not enough of you was in frame. Record at least a few seconds with your whole body visible.")
      return
    }
    setStatus("uploading")
    try {
      const fa = await create.mutateAsync({ exercise, fps: SAMPLE_FPS, frames })
      const q = new URLSearchParams({ exercise, ...(workoutId ? { workout: workoutId } : {}) })
      navigate(`/form/report/${fa.id}?${q}`, { replace: true })
    } catch (e) {
      setStatus("ready")
      toast.error((e as Error).message)
    }
  }

  // ---- uploaded video: play it once, sampling as it plays
  async function onFile(file: File) {
    const v = videoRef.current!
    v.srcObject = null
    v.src = URL.createObjectURL(file)
    v.muted = true
    await v.play().catch(() => undefined)
    v.currentTime = 0
    begin()
    setStatus("processing")
    v.onended = () => {
      setStatus("recording")
      void stop()
    }
  }

  const mirrored = source === "camera" && facing === "user"
  const busy = status === "uploading"

  return (
    <>
      <PageHeader
        title={`Form check: ${name}`}
        description={tips?.camera}
        action={
          <Badge variant="outline" className="gap-1 font-normal text-muted-foreground">
            <ShieldCheck className="size-3" />
            Video stays on device
          </Badge>
        }
      />

      <Tabs value={source} onValueChange={(v) => setSource(v as "camera" | "upload")} className="mb-4">
        <TabsList className="w-full">
          <TabsTrigger value="camera" disabled={status === "recording" || busy}>
            <Camera />
            Camera
          </TabsTrigger>
          <TabsTrigger value="upload" disabled={status === "recording" || busy}>
            <FileVideo />
            Upload video
          </TabsTrigger>
        </TabsList>
      </Tabs>

      {error && (
        <Alert variant="destructive" className="mb-4">
          <AlertTitle>Can't start the camera</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <Card className="overflow-hidden py-0">
        <CardContent className="relative aspect-[3/4] bg-black p-0 sm:aspect-video">
          <video ref={videoRef} playsInline muted className={cn("absolute inset-0 size-full object-contain", mirrored && "-scale-x-100")} />
          <canvas ref={canvasRef} className={cn("absolute inset-0 size-full object-contain", mirrored && "-scale-x-100")} />

          {status === "loading" && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-sm text-white/80">
              <Spinner className="size-6" />
              Loading pose model…
            </div>
          )}

          {(status === "recording" || status === "processing") && (
            <div className="absolute inset-x-0 top-0 flex items-start justify-between p-3 text-white">
              <div className="rounded-md bg-black/60 px-3 py-2 backdrop-blur">
                <div className="text-xs uppercase tracking-wide text-white/70">{exercise === "plank" ? "Hold" : "Reps"}</div>
                <div className="text-3xl font-semibold tabular-nums">{exercise === "plank" ? `${seconds}s` : reps}</div>
              </div>
              <div className="flex items-center gap-2 rounded-md bg-black/60 px-3 py-2 text-sm backdrop-blur">
                <span className="size-2 animate-pulse rounded-full bg-red-500" />
                {status === "processing" ? "Analyzing video" : `${seconds}s`}
              </div>
            </div>
          )}

          {status === "ready" && source === "camera" && !posed && (
            <div className="absolute inset-x-0 bottom-0 p-3 text-center text-sm text-white/90">
              <span className="rounded-md bg-black/60 px-3 py-1.5">Step back until your whole body is visible</span>
            </div>
          )}

          {busy && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-black/60 text-sm text-white">
              <Spinner className="size-6" />
              Analyzing {framesRef.current.length} frames…
            </div>
          )}
        </CardContent>
      </Card>

      <p className="mt-3 text-sm text-muted-foreground">{tips?.cue}</p>

      <div className="mt-4 flex gap-2">
        {source === "camera" ? (
          <>
            {status === "recording" ? (
              <Button size="lg" variant="destructive" className="flex-1" onClick={() => void stop()}>
                <CircleStop />
                Stop and analyze
              </Button>
            ) : (
              <Button size="lg" className="flex-1" onClick={begin} disabled={status !== "ready" || busy}>
                <span className="size-2.5 rounded-full bg-red-500" />
                Start recording
              </Button>
            )}
            <Button
              size="lg"
              variant="outline"
              aria-label="Switch camera"
              onClick={() => setFacing((f) => (f === "user" ? "environment" : "user"))}
              disabled={status === "recording" || busy}
            >
              <RefreshCw />
            </Button>
          </>
        ) : (
          <Button size="lg" asChild className="flex-1" disabled={status !== "ready"}>
            <label className={cn("cursor-pointer", status !== "ready" && "pointer-events-none opacity-50")}>
              <FileVideo />
              Choose a video
              <input type="file" accept="video/*" className="sr-only" onChange={(e) => e.target.files?.[0] && void onFile(e.target.files[0])} />
            </label>
          </Button>
        )}
      </div>
    </>
  )
}
