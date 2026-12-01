import { describe, expect, test } from 'vitest'
import { createAudioPlayer } from './player.ts'

type Source = { buffer: { id: string } | null; started: number | null; stopped: boolean; onended: (() => void) | null }

function fakeContext() {
  const sources: Source[] = []
  const ctx = {
    currentTime: 0,
    destination: {},
    state: 'running',
    resume: async () => {},
    decodeAudioData: (data: ArrayBuffer) =>
      Promise.resolve({ id: new TextDecoder().decode(data), duration: 1 }),
    createBufferSource: () => {
      const s: Source & Record<string, unknown> = {
        buffer: null,
        started: null,
        stopped: false,
        onended: null,
        connect: () => {},
        start: (when: number) => {
          s.started = when
        },
        stop: () => {
          s.stopped = true
        },
      }
      sources.push(s)
      return s
    },
  }
  return { ctx: ctx as unknown as AudioContext, sources }
}

const flush = () => new Promise((r) => setTimeout(r, 0))

describe('audio player', () => {
  test('plays chunks back to back in arrival order', async () => {
    const { ctx, sources } = fakeContext()
    const speaking: boolean[] = []
    const player = createAudioPlayer(() => ctx, (s) => speaking.push(s))
    player.play(btoa('a'))
    player.play(btoa('b'))
    await flush()
    expect(sources.map((s) => s.buffer?.id)).toEqual(['a', 'b'])
    expect(sources.map((s) => s.started)).toEqual([0, 1])
    expect(speaking).toContain(true)
    sources.forEach((s) => s.onended?.())
    expect(speaking.at(-1)).toBe(false)
  })

  test('flush stops what plays and drops what is pending', async () => {
    const { ctx, sources } = fakeContext()
    const player = createAudioPlayer(() => ctx, () => {})
    player.play(btoa('a'))
    await flush()
    player.play(btoa('b'))
    player.flush()
    await flush()
    expect(sources).toHaveLength(1)
    expect(sources[0].stopped).toBe(true)
  })

  test('onStart fires when each chunk starts playing, not after a flush', async () => {
    const { ctx } = fakeContext()
    const started: string[] = []
    const player = createAudioPlayer(() => ctx, () => {})
    player.play(btoa('a'), () => started.push('a'))
    await flush()
    await flush()
    expect(started).toEqual(['a'])
    player.play(btoa('b'), () => started.push('b'))
    player.flush()
    await flush()
    await flush()
    expect(started).toEqual(['a'])
  })
})
