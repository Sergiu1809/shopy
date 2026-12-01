// The mic (GH-53): MediaRecorder (audio/mp4 on Safari, audio/webm elsewhere) with a simple
// end of speech: after speech was heard, ~1.2 s of quiet stops it; a tap stops it too; 30 s max.
const QUIET_MS = 1200
const MAX_MS = 30_000
const SPEECH_RMS = 0.04
const QUIET_RMS = 0.02
// Barge-in (GH-53, brief §9.4): while the assistant speaks, only louder speech held this long
// counts, so its own voice from the iPhone speaker (after echo cancellation) does not.
export const BARGE_IN_RMS = 0.1
export const BARGE_IN_MS = 300
const TICK_MS = 100

export type Recording = { audio: ArrayBuffer; mimeType: 'audio/mp4' | 'audio/webm'; durationMs: number }
export type Recorder = { stop(): void; cancel(): void; done: Promise<Recording | null> }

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
// `onBargeIn` (barge-in mode): speech counts only above BARGE_IN_RMS for BARGE_IN_MS; then
// onBargeIn runs once and the recording goes on as a normal utterance. cancel() gives null.
export async function startRecording(ctx: AudioContext, noSpeechMs?: number, onBargeIn?: () => void): Promise<Recorder> {
  const mimeType = pickMimeType((t) => MediaRecorder.isTypeSupported(t)) ?? 'audio/webm'
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true },
  })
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
  let loudMs = 0

  const timer = setInterval(() => {
    analyser.getByteTimeDomainData(samples)
    let sum = 0
    for (const s of samples) sum += ((s - 128) / 128) ** 2
    const rms = Math.sqrt(sum / samples.length)
    const now = Date.now()
    if (onBargeIn && !heard) {
      loudMs = rms > BARGE_IN_RMS ? loudMs + TICK_MS : 0
      if (loudMs >= BARGE_IN_MS) {
        heard = true
        onBargeIn()
      }
    } else if (rms > SPEECH_RMS) {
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
    if (now - started > MAX_MS) {
      if (onBargeIn && !heard) silent = true
      stop()
    }
  }, TICK_MS)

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
  function cancel() {
    silent = true
    stop()
  }
  return { stop, cancel, done }
}
