// `/ws/assistant` protocol v1 (C-002, docs/API.md): the server events this client understands.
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

type Base = { v: 1 }
export type ServerEvent =
  | (Base & { type: 'agent.text.delta'; turn_id: string; text: string })
  | (Base & { type: 'ui.show_products'; turn_id: string; products: ProductCard[] })
  | (Base & { type: 'ui.show_images'; turn_id: string; product_id: number; images: ProductImage[] })
  | (Base & { type: 'limit.reached'; turn_id: string; text: string })
  | (Base & { type: 'agent.turn.done'; turn_id: string; status: 'completed' | 'cancelled' | 'limit' | 'error' })
  | (Base & { type: 'error'; code: string; message: string; turn_id?: string })

const KNOWN = new Set<string>([
  'agent.text.delta',
  'ui.show_products',
  'ui.show_images',
  'limit.reached',
  'agent.turn.done',
  'error',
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
