// Spoken replies (GH-53): decodes agent.audio.chunk audio and plays it back to back, in arrival
// order, through Web Audio. flush() stops at once and drops anything pending (Stop, turn.cancel).
// onStart (GH-52): called when that chunk starts playing, so its text can appear in sync.
export type AudioPlayer = { play(base64: string, onStart?: () => void): void; flush(): void }

function bytes(base64: string): ArrayBuffer {
  const raw = atob(base64)
  const out = new Uint8Array(raw.length)
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i)
  return out.buffer
}

export function createAudioPlayer(getContext: () => AudioContext, onSpeaking: (speaking: boolean) => void): AudioPlayer {
  let generation = 0
  let chain: Promise<void> = Promise.resolve()
  let endTime = 0
  let pending = 0
  const playing = new Set<AudioBufferSourceNode>()
  const report = () => onSpeaking(pending > 0 || playing.size > 0)

  return {
    play(base64, onStart) {
      const gen = generation
      const ctx = getContext()
      pending++
      report()
      chain = chain.then(async () => {
        try {
          const buffer = await ctx.decodeAudioData(bytes(base64))
          if (gen !== generation) return
          const source = ctx.createBufferSource()
          source.buffer = buffer
          source.connect(ctx.destination)
          const when = Math.max(ctx.currentTime, endTime)
          endTime = when + buffer.duration
          playing.add(source)
          source.onended = () => {
            playing.delete(source)
            report()
          }
          source.start(when)
          if (onStart) {
            setTimeout(() => {
              if (gen === generation) onStart()
            }, Math.max(0, (when - ctx.currentTime) * 1000))
          }
        } catch {
          // An undecodable chunk is skipped.
        } finally {
          if (gen === generation) {
            pending--
            report()
          }
        }
      })
    },
    flush() {
      generation++
      pending = 0
      endTime = 0
      playing.forEach((s) => {
        s.onended = null
        s.stop()
      })
      playing.clear()
      report()
    },
  }
}
