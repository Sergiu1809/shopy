// `/ws/assistant` protocol v1 (C-002, docs/API.md): the server events this client understands.
import type { ProposalChange } from '../http.ts'

export const PROTOCOL_VERSION = 1
export const MAX_UTTERANCE_CHARS = 500

export type Variant = { id: number; attributes: Record<string, unknown>; price_minor: number; stock: number }
export type ProductCard = {
  id: number
  name: string
  brand: string
  rating_avg: string | null
  rating_count: number
  variants: Variant[]
}
export type ProductImage = { id: number; alt_text: string | null; position: number }

// GH-40: cart, proposal and order events (docs/API.md, Server → client and Order events).
export type CartLine = {
  variant_id: number
  product_id: number
  name: string
  brand: string
  attributes: Record<string, unknown>
  quantity: number
  unit_price_minor: number
  line_total_minor: number
}
export type Cart = { lines: CartLine[]; subtotal_minor: number; shipping_minor: number; total_minor: number }
export type Address = {
  label: string | null
  full_name: string
  phone: string
  street: string
  city: string
  county: string
  postal_code: string
}
export type CardRef = { id: number; brand: string; last4: string }
/** An order proposal; a cancellation (GH-38) has kind "cancellation" and its order_id. */
export type Proposal = {
  id: number
  status: string
  lines: CartLine[]
  subtotal_minor: number
  shipping_minor: number
  total_minor: number
  address: Address | null
  payment_method: CardRef | null
  summary_text: string
  expires_at: string
  kind?: 'cancellation'
  order_id?: number
}
export type { ProposalChange }

type Base = { v: 1 }
export type ServerEvent =
  | (Base & { type: 'agent.text.delta'; turn_id: string; text: string })
  | (Base & { type: 'transcript.final'; turn_id: string; text: string })
  | (Base & { type: 'agent.audio.chunk'; turn_id: string; seq: number; mime_type: string; audio: string; text?: string })
  | (Base & { type: 'ui.show_products'; turn_id: string; products: ProductCard[] })
  | (Base & { type: 'ui.show_images'; turn_id: string; product_id: number; images: ProductImage[] })
  | (Base & { type: 'limit.reached'; turn_id: string; text: string })
  | (Base & { type: 'agent.turn.done'; turn_id: string; status: 'completed' | 'cancelled' | 'limit' | 'error' })
  | (Base & { type: 'error'; code: string; message: string; turn_id?: string })
  | (Base & { type: 'ui.cart_updated'; turn_id: string; cart: Cart })
  | (Base & { type: 'proposal.created'; turn_id: string; proposal: Proposal })
  | (Base & { type: 'proposal.ambiguous'; turn_id: string; proposal_id: number; ambiguous_count: number })
  | (Base & { type: 'proposal.screen_fallback'; turn_id: string; proposal_id: number })
  | (Base & { type: 'confirmation.required'; turn_id: string; proposal_id: number; expires_at: string })
  | (Base & { type: 'proposal.invalidated'; turn_id: string; proposal_id: number; changes: ProposalChange[] })
  | (Base & { type: 'proposal.expired'; turn_id: string; proposal_id: number })
  | (Base & { type: 'order.placed'; order_id: number; status: string; total_minor: number; turn_id?: undefined })
  | (Base & { type: 'order.payment_failed'; order_id: number; turn_id?: undefined })
  | (Base & { type: 'conversation.history'; messages: { role: 'user' | 'assistant'; text: string }[]; turn_id?: undefined })
  | (Base & { type: 'order.cancelled'; order_id: number; status: string; total_minor: number; turn_id?: undefined })

const KNOWN = new Set<string>([
  'agent.text.delta',
  'transcript.final',
  'agent.audio.chunk',
  'ui.show_products',
  'ui.show_images',
  'limit.reached',
  'agent.turn.done',
  'error',
  'ui.cart_updated',
  'proposal.created',
  'proposal.ambiguous',
  'proposal.screen_fallback',
  'confirmation.required',
  'proposal.invalidated',
  'proposal.expired',
  'order.placed',
  'order.payment_failed',
  'order.cancelled',
  'conversation.history',
])

/** The event, or null for bad JSON, another version or an unknown type (ignored). */
export function parseServerEvent(data: unknown): ServerEvent | null {
  if (typeof data !== 'string') return null
  let value: unknown
  try {
    value = JSON.parse(data)
  } catch {
    return null
  }
  if (typeof value !== 'object' || value === null) return null
  const { type, v } = value as Record<string, unknown>
  if (v !== PROTOCOL_VERSION || typeof type !== 'string' || !KNOWN.has(type)) return null
  return value as ServerEvent
}
