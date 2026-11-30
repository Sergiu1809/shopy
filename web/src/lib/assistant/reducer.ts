// The assistant screen state (A6, A7): one pure reducer over the client's events.
// Events of a turn other than the current one are ignored.
import type { ClientEvent } from '../ws/assistantClient.ts'
import type { ProductCard, ProductImage } from '../ws/protocol.ts'

export type Message = { id: string; role: 'user' | 'assistant' | 'limit'; text: string }
export type ImageGroup = { product_id: number; images: ProductImage[] }

export type AssistantState = {
  status: 'idle' | 'thinking'
  turnId: string | null
  messages: Message[]
  products: ProductCard[]
  images: ImageGroup[]
  lastReply: string
  alert: string | null
}

export type AssistantAction = { type: 'sent'; turnId: string; text: string } | { type: 'event'; event: ClientEvent }

export const initialState: AssistantState = {
  status: 'idle',
  turnId: null,
  messages: [],
  products: [],
  images: [],
  lastReply: '',
  alert: null,
}

// Fixed English texts; the server's message is never shown as is (A7, D-021).
export const ALERTS = {
  assistant_unavailable: 'The assistant is unavailable right now. Try again in a moment.',
  turn_in_progress: 'Wait for the current reply to finish.',
  connection_lost: 'Connection lost. Send your message again.',
  generic: 'Something went wrong. Try again.',
} as const

function upsert(messages: Message[], message: Message, append: boolean): Message[] {
  const i = messages.findIndex((m) => m.id === message.id)
  if (i === -1) return [...messages, message]
  const next = [...messages]
  next[i] = append ? { ...message, text: messages[i].text + message.text } : message
  return next
}

export function reduce(state: AssistantState, action: AssistantAction): AssistantState {
  if (action.type === 'sent') {
    return {
      ...state,
      status: 'thinking',
      turnId: action.turnId,
      messages: [...state.messages, { id: `${action.turnId}:user`, role: 'user', text: action.text }],
      images: [],
      alert: null,
    }
  }
  const event = action.event
  if (event.type === 'error' && event.turn_id === undefined) {
    return { ...state, status: 'idle', turnId: null, alert: ALERTS.generic }
  }
  if (state.turnId === null || event.turn_id !== state.turnId) return state
  const turnId = state.turnId
  switch (event.type) {
    case 'agent.text.delta': {
      const messages = upsert(state.messages, { id: `${turnId}:assistant`, role: 'assistant', text: event.text }, true)
      return { ...state, messages, lastReply: messages.find((m) => m.id === `${turnId}:assistant`)?.text ?? '' }
    }
    case 'limit.reached':
      return {
        ...state,
        messages: upsert(state.messages, { id: `${turnId}:limit`, role: 'limit', text: event.text }, false),
        lastReply: event.text,
      }
    case 'ui.show_products':
      return { ...state, products: event.products }
    case 'ui.show_images':
      return { ...state, images: [...state.images, { product_id: event.product_id, images: event.images }] }
    case 'agent.turn.done':
      return { ...state, status: 'idle', turnId: null }
    case 'error':
      if (event.code === 'assistant_unavailable') return { ...state, alert: ALERTS.assistant_unavailable }
      return {
        ...state,
        status: 'idle',
        turnId: null,
        alert: event.code === 'turn_in_progress' ? ALERTS.turn_in_progress : ALERTS.generic,
      }
    case 'connection.lost':
      return { ...state, status: 'idle', turnId: null, alert: ALERTS.connection_lost }
  }
}
