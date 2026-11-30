// The assistant socket client (A3): connects lazily on the first send, starts the session,
// then sends utterances. A close ends the session; the next send opens a new one (D-018).
// A 4401 close refreshes the token once and resends the running turn. No reconnect loop.
import { MAX_UTTERANCE_CHARS, PROTOCOL_VERSION, parseServerEvent, type ServerEvent } from './protocol.ts'

export const CLOSE_UNAUTHORIZED = 4401

export type ClientEvent = ServerEvent | { type: 'connection.lost'; turn_id: string | null }

export type AssistantClient = {
  /** Sends one utterance; returns its turn id, or null when the text is empty or too long. */
  send(text: string): string | null
  close(): void
}

export type AssistantClientOptions = {
  url: string
  getToken: () => Promise<string>
  refreshToken: () => Promise<string>
  onEvent: (event: ClientEvent) => void
  WebSocketImpl?: typeof WebSocket
  newId?: () => string
}

function uuid(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  // randomUUID needs a secure context (an iPhone on a LAN address over http has none).
  const b = crypto.getRandomValues(new Uint8Array(16))
  b[6] = (b[6] & 0x0f) | 0x40
  b[8] = (b[8] & 0x3f) | 0x80
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('')
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}

export function createAssistantClient(options: AssistantClientOptions): AssistantClient {
  const Impl = options.WebSocketImpl ?? WebSocket
  const newId = options.newId ?? uuid
  let socket: WebSocket | null = null
  let ready = false
  let queue: string[] = []
  let pending: { turnId: string; frame: string; retried: boolean } | null = null
  let closedByUs = false

  function open(tokenSource: () => Promise<string>) {
    const ws = new Impl(options.url)
    socket = ws
    ready = false
    ws.onopen = () => {
      tokenSource().then(
        (accessToken) => {
          if (socket !== ws) return
          ws.send(JSON.stringify({ type: 'session.start', v: PROTOCOL_VERSION, access_token: accessToken }))
          ready = true
          const frames = queue
          queue = []
          frames.forEach((f) => ws.send(f))
        },
        () => ws.close(),
      )
    }
    ws.onmessage = (message: MessageEvent) => {
      if (socket !== ws) return
      const event = parseServerEvent(message.data)
      if (!event) return
      if (event.type === 'agent.turn.done' && pending?.turnId === event.turn_id) pending = null
      options.onEvent(event)
    }
    ws.onclose = (close: CloseEvent) => {
      if (socket !== ws) return
      socket = null
      ready = false
      queue = []
      if (closedByUs || !pending) return
      const turn = pending
      if (close.code === CLOSE_UNAUTHORIZED && !turn.retried) {
        turn.retried = true
        options.refreshToken().then(
          (fresh) => {
            if (pending !== turn || closedByUs) return
            queue.push(turn.frame)
            open(async () => fresh)
          },
          () => {
            if (pending !== turn) return
            pending = null
            options.onEvent({ type: 'connection.lost', turn_id: turn.turnId })
          },
        )
        return
      }
      pending = null
      options.onEvent({ type: 'connection.lost', turn_id: turn.turnId })
    }
  }

  return {
    send(raw) {
      const text = raw.trim()
      if (text.length === 0 || text.length > MAX_UTTERANCE_CHARS) return null
      closedByUs = false
      const turnId = newId()
      const frame = JSON.stringify({ type: 'text.utterance', v: PROTOCOL_VERSION, turn_id: turnId, text })
      pending = { turnId, frame, retried: false }
      if (socket && ready) socket.send(frame)
      else {
        queue.push(frame)
        if (!socket) open(options.getToken)
      }
      return turnId
    },
    close() {
      closedByUs = true
      pending = null
      const ws = socket
      socket = null
      ws?.close()
    },
  }
}
