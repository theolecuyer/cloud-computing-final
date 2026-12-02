import { useEffect, useRef, useState } from "react"
import { Mic, Square } from "lucide-react"
import { toast } from "sonner"

import { useVoiceLog } from "@/app/queries"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import type { VoiceLog } from "@/lib/api"
import { cn } from "@/lib/utils"

const MAX_MS = 6000

function pickMime(): string {
  for (const m of ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"]) {
    if (typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(m)) return m
  }
  return ""
}

async function toBase64(blob: Blob): Promise<string> {
  const buf = new Uint8Array(await blob.arrayBuffer())
  let s = ""
  for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000))
  return btoa(s)
}

/** Tap to start, tap to stop (auto-stops after 6 s). Audio is transcribed server-side then discarded. */
export function VoiceButton({ onResult, disabled }: { onResult: (v: VoiceLog) => void; disabled?: boolean }) {
  const voice = useVoiceLog()
  const [recording, setRecording] = useState(false)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const timerRef = useRef<number | undefined>(undefined)

  useEffect(() => () => {
    window.clearTimeout(timerRef.current)
    recorderRef.current?.stream.getTracks().forEach((t) => t.stop())
  }, [])

  async function start() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
      const mime = pickMime()
      const rec = new MediaRecorder(stream, mime ? { mimeType: mime, audioBitsPerSecond: 32000 } : undefined)
      const chunks: Blob[] = []
      rec.ondataavailable = (e) => e.data.size && chunks.push(e.data)
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop())
        setRecording(false)
        const blob = new Blob(chunks, { type: rec.mimeType || mime || "audio/webm" })
        if (blob.size < 1500) return toast.error("Didn't catch that. Tap and say something like “225 for 5”.")
        try {
          onResult(await voice.mutateAsync({ audio_b64: await toBase64(blob), mime: blob.type }))
        } catch (e) {
          toast.error((e as Error).message)
        }
      }
      recorderRef.current = rec
      rec.start()
      setRecording(true)
      timerRef.current = window.setTimeout(() => rec.state === "recording" && rec.stop(), MAX_MS)
    } catch (e) {
      toast.error((e as Error).name === "NotAllowedError" ? "Microphone access was denied." : "Couldn't start the microphone.")
    }
  }

  function stop() {
    window.clearTimeout(timerRef.current)
    if (recorderRef.current?.state === "recording") recorderRef.current.stop()
  }

  return (
    <Button
      variant={recording ? "destructive" : "outline"}
      size="icon"
      aria-label={recording ? "Stop recording" : "Log a set by voice"}
      title={recording ? "Stop" : "Say a set, e.g. “225 for 5 at RPE 8”"}
      onClick={recording ? stop : start}
      disabled={disabled || voice.isPending}
      className={cn(recording && "animate-pulse")}
    >
      {voice.isPending ? <Spinner /> : recording ? <Square /> : <Mic />}
    </Button>
  )
}
