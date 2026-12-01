// The mic (GH-53): MediaRecorder (audio/mp4 on Safari, audio/webm elsewhere) with a simple
// end of speech: after speech was heard, ~1.2 s of quiet stops it; a tap stops it too; 30 s max.
const QUIET_MS = 1200
const MAX_MS = 30_000
const SPEECH_RMS = 0.04
const QUIET_RMS = 0.02

export type Recording = { audio: ArrayBuffer; mimeType: 'audio/mp4' | 'audio/webm'; durationMs: number }
export type Recorder = { stop(): void; done: Promise<Recording | null> }

export function pickMimeType(isSupported: (type: string) => boolean): 'audio/mp4' | 'audio/webm' | null {
  if (isSupported('audio/mp4')) return 'audio/mp4'
  if (isSupported('audio/webm')) return 'audio/webm'
  return null
}

export function voiceSupported(): boolean {
  return (
    typeof MediaRecorder !== 'undefined' &&
    typeof AudioContext !== 'undefined' &&
    !!navigator.mediaDevices?.getUserMedia &&
    pickMimeType((t) => MediaRecorder.isTypeSupported(t)) !== null
  )
}

/** Starts recording; `done` resolves with the audio, or null when nothing was recorded. */
// `noSpeechMs` (hands-free restart): no speech by then stops it and `done` gives null.
export async function startRecording(ctx: AudioContext, noSpeechMs?: number): Promise<Recorder> {
  const mimeType = pickMimeType((t) => MediaRecorder.isTypeSupported(t)) ?? 'audio/webm'
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  const recorder = new MediaRecorder(stream, { mimeType })
  const chunks: Blob[] = []
  const started = Date.now()
  const analyser = ctx.createAnalyser()
  const source = ctx.createMediaStreamSource(stream)
  source.connect(analyser)
  const samples = new Uint8Array(analyser.fftSize)
  let heard = false
  let quietSince = 0
  let silent = false

  const timer = setInterval(() => {
    analyser.getByteTimeDomainData(samples)
    let sum = 0
    for (const s of samples) sum += ((s - 128) / 128) ** 2
    const rms = Math.sqrt(sum / samples.length)
    const now = Date.now()
    if (rms > SPEECH_RMS) {
      heard = true
      quietSince = 0
    } else if (heard && rms < QUIET_RMS) {
      quietSince ||= now
      if (now - quietSince > QUIET_MS) stop()
    }
    if (noSpeechMs && !heard && now - started > noSpeechMs) {
      silent = true
      stop()
    }
    if (now - started > MAX_MS) stop()
  }, 100)

  function stop() {
    clearInterval(timer)
    if (recorder.state !== 'inactive') recorder.stop()
  }

  const done = new Promise<Recording | null>((resolve) => {
    recorder.ondataavailable = (e) => chunks.push(e.data)
    recorder.onstop = async () => {
      source.disconnect()
      stream.getTracks().forEach((t) => t.stop())
      const durationMs = Math.min(MAX_MS, Date.now() - started)
      const blob = new Blob(chunks, { type: mimeType })
      if (silent || blob.size === 0 || durationMs < 300) return resolve(null)
      resolve({ audio: await blob.arrayBuffer(), mimeType, durationMs })
    }
  })
  recorder.start()
  return { stop, done }
}
