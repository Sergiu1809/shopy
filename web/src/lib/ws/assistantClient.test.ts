import { beforeEach, describe, expect, test, vi } from 'vitest'
import { FakeWebSocket } from '../../test/fakeWebSocket.ts'
import { createAssistantClient, type ClientEvent } from './assistantClient.ts'

const TURN = '0b6a3c1e-2f4d-4a5b-8c7d-9e0f1a2b3c4d'
const flush = () => new Promise((r) => setTimeout(r, 0))

function setup(overrides: { refreshToken?: () => Promise<string> } = {}) {
  const events: ClientEvent[] = []
  let id = 0
  const client = createAssistantClient({
    url: 'ws://api/ws/assistant',
    getToken: async () => 'tok-1',
    refreshToken: overrides.refreshToken ?? (async () => 'tok-2'),
    WebSocketImpl: FakeWebSocket as unknown as typeof WebSocket,
    onEvent: (e) => events.push(e),
    newId: () => (id++ === 0 ? TURN : `00000000-0000-4000-8000-00000000000${id}`),
  })
  return { client, events }
}

beforeEach(() => FakeWebSocket.reset())

describe('assistant client', () => {
  test('connects lazily on the first send: session.start, then the utterance', async () => {
    const { client } = setup()
    expect(FakeWebSocket.instances).toHaveLength(0)
    const turnId = client.send('  Vreau un hanorac  ')
    expect(turnId).toBe(TURN)
    const ws = FakeWebSocket.last()
    expect(ws.url).toBe('ws://api/ws/assistant')
    ws.open()
    await flush()
    expect(ws.sent).toEqual([
      { type: 'session.start', v: 1, access_token: 'tok-1' },
      { type: 'text.utterance', v: 1, turn_id: TURN, text: 'Vreau un hanorac' },
    ])
  })

  test('a second send reuses the open socket', async () => {
    const { client } = setup()
    client.send('unu')
    const ws = FakeWebSocket.last()
    ws.open()
    await flush()
    ws.receive({ type: 'agent.turn.done', v: 1, turn_id: TURN, status: 'completed' })
    client.send('doi')
    await flush()
    expect(FakeWebSocket.instances).toHaveLength(1)
    expect(ws.sent).toHaveLength(3)
  })

  test('empty or too long text is not sent', () => {
    const { client } = setup()
    expect(client.send('   ')).toBeNull()
    expect(client.send('a'.repeat(501))).toBeNull()
    expect(FakeWebSocket.instances).toHaveLength(0)
  })

  test('passes v1 events on; ignores unknown types, other versions and bad JSON', async () => {
    const { client, events } = setup()
    client.send('salut')
    const ws = FakeWebSocket.last()
    ws.open()
    await flush()
    ws.receive({ type: 'agent.text.delta', v: 1, turn_id: TURN, text: 'Bună' })
    ws.receive({ type: 'agent.text.delta', v: 2, turn_id: TURN, text: 'x' })
    ws.receive({ type: 'cart.updated', v: 1 })
    ws.receive('not json')
    expect(events).toEqual([{ type: 'agent.text.delta', v: 1, turn_id: TURN, text: 'Bună' }])
  })

  test('a close while a turn runs reports connection.lost; the next send opens a new session', async () => {
    const { client, events } = setup()
    client.send('unu')
    const first = FakeWebSocket.last()
    first.open()
    await flush()
    first.serverClose(1006)
    expect(events).toEqual([{ type: 'connection.lost', turn_id: TURN }])
    client.send('doi')
    const second = FakeWebSocket.last()
    expect(second).not.toBe(first)
    second.open()
    await flush()
    expect(second.sent[0]).toMatchObject({ type: 'session.start' })
  })

  test('4401 refreshes once and resends the turn on a new socket', async () => {
    const refreshToken = vi.fn(async () => 'tok-2')
    const { client, events } = setup({ refreshToken })
    client.send('salut')
    const first = FakeWebSocket.last()
    first.open()
    await flush()
    first.serverClose(4401)
    await flush()
    expect(refreshToken).toHaveBeenCalledTimes(1)
    const second = FakeWebSocket.last()
    expect(second).not.toBe(first)
    second.open()
    await flush()
    expect(second.sent).toEqual([
      { type: 'session.start', v: 1, access_token: 'tok-2' },
      { type: 'text.utterance', v: 1, turn_id: TURN, text: 'salut' },
    ])
    second.serverClose(4401)
    await flush()
    expect(refreshToken).toHaveBeenCalledTimes(1)
    expect(FakeWebSocket.instances).toHaveLength(2)
    expect(events).toEqual([{ type: 'connection.lost', turn_id: TURN }])
  })

  test('4401 with a failed refresh reports connection.lost', async () => {
    const { client, events } = setup({ refreshToken: async () => Promise.reject(new Error('401')) })
    client.send('salut')
    const ws = FakeWebSocket.last()
    ws.open()
    await flush()
    ws.serverClose(4401)
    await flush()
    expect(FakeWebSocket.instances).toHaveLength(1)
    expect(events).toEqual([{ type: 'connection.lost', turn_id: TURN }])
  })

  test('close() closes the socket without reporting', async () => {
    const { client, events } = setup()
    client.send('salut')
    FakeWebSocket.last().open()
    await flush()
    client.close()
    expect(FakeWebSocket.last().readyState).toBe(FakeWebSocket.CLOSED)
    expect(events).toEqual([])
  })
})

describe('voice (GH-53)', () => {
  test('sendAudio sends the header then the binary frame; cancel sends turn.cancel', async () => {
    const { client } = setup()
    const audio = new Uint8Array([1, 2, 3]).buffer
    const turnId = client.sendAudio(audio, 'audio/mp4', 2500, true)
    expect(turnId).toBe(TURN)
    const ws = FakeWebSocket.last()
    ws.open()
    await flush()
    expect(ws.sent[1]).toEqual({
      type: 'audio.utterance',
      v: 1,
      turn_id: TURN,
      mime_type: 'audio/mp4',
      duration_ms: 2500,
      speak: true,
    })
    expect(ws.sent[2]).toBe(audio)
    client.cancel(TURN)
    expect(ws.sent[3]).toEqual({ type: 'turn.cancel', v: 1, turn_id: TURN })
  })

  test('send with speak adds the flag', async () => {
    const { client } = setup()
    client.send('salut', true)
    const ws = FakeWebSocket.last()
    ws.open()
    await flush()
    expect(ws.sent[1]).toMatchObject({ type: 'text.utterance', speak: true })
  })
})
