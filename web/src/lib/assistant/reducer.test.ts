import { describe, expect, test } from 'vitest'
import { initialState, reduce, type AssistantState } from './reducer.ts'

const T1 = '11111111-1111-4111-8111-111111111111'
const T2 = '22222222-2222-4222-8222-222222222222'
const product = (id: number) => ({
  id,
  name: `P${id}`,
  brand: 'B',
  rating_avg: '4.30',
  rating_count: 2,
  variants: [{ id: id * 10, attributes: {}, price_minor: 1000, stock: 1 }],
})

function run(...actions: Parameters<typeof reduce>[1][]): AssistantState {
  return actions.reduce(reduce, initialState)
}
const sent = (turnId: string, text: string) => ({ type: 'sent', turnId, text }) as const
const ev = (event: Record<string, unknown>) => ({ type: 'event', event: { v: 1, ...event } }) as Parameters<typeof reduce>[1]

describe('assistant reducer', () => {
  test('a sent utterance shows in the transcript and starts thinking', () => {
    const s = run(sent(T1, 'Salut'))
    expect(s.status).toBe('thinking')
    expect(s.messages).toEqual([{ id: `${T1}:user`, role: 'user', text: 'Salut' }])
  })

  test('a completed turn: reply, products, images, then idle', () => {
    const s = run(
      sent(T1, 'Salut'),
      ev({ type: 'agent.text.delta', turn_id: T1, text: 'Bună' }),
      ev({ type: 'agent.text.delta', turn_id: T1, text: ' ziua' }),
      ev({ type: 'ui.show_products', turn_id: T1, products: [product(1)] }),
      ev({ type: 'ui.show_images', turn_id: T1, product_id: 1, images: [{ id: 5, alt_text: 'Față', position: 1 }] }),
      ev({ type: 'agent.turn.done', turn_id: T1, status: 'completed' }),
    )
    expect(s.status).toBe('idle')
    expect(s.messages.at(-1)).toEqual({ id: `${T1}:assistant`, role: 'assistant', text: 'Bună ziua' })
    expect(s.products.map((p) => p.id)).toEqual([1])
    expect(s.images).toEqual([{ product_id: 1, images: [{ id: 5, alt_text: 'Față', position: 1 }] }])
    expect(s.lastReply).toBe('Bună ziua')
  })

  test('results persist across turns until replaced; images clear on the next utterance', () => {
    const s = run(
      sent(T1, 'a'),
      ev({ type: 'ui.show_products', turn_id: T1, products: [product(1)] }),
      ev({ type: 'ui.show_images', turn_id: T1, product_id: 1, images: [] }),
      ev({ type: 'agent.turn.done', turn_id: T1, status: 'completed' }),
      sent(T2, 'b'),
    )
    expect(s.products.map((p) => p.id)).toEqual([1])
    expect(s.images).toEqual([])
    const r = reduce(s, ev({ type: 'ui.show_products', turn_id: T2, products: [product(2), product(3)] }))
    expect(r.products.map((p) => p.id)).toEqual([2, 3])
  })

  test('events of another turn are ignored', () => {
    const s = run(
      sent(T1, 'a'),
      ev({ type: 'agent.turn.done', turn_id: T1, status: 'completed' }),
      sent(T2, 'b'),
      ev({ type: 'agent.text.delta', turn_id: T1, text: 'late' }),
      ev({ type: 'ui.show_products', turn_id: T1, products: [product(9)] }),
      ev({ type: 'agent.turn.done', turn_id: T1, status: 'completed' }),
    )
    expect(s.status).toBe('thinking')
    expect(s.messages.map((m) => m.text)).toEqual(['a', 'b'])
    expect(s.products).toEqual([])
  })

  test('limit.reached shows its text as a limit bubble', () => {
    const s = run(
      sent(T1, 'a'),
      ev({ type: 'limit.reached', turn_id: T1, text: 'Limita zilnică a fost atinsă.' }),
      ev({ type: 'agent.turn.done', turn_id: T1, status: 'limit' }),
    )
    expect(s.messages.at(-1)).toEqual({ id: `${T1}:limit`, role: 'limit', text: 'Limita zilnică a fost atinsă.' })
    expect(s.lastReply).toBe('Limita zilnică a fost atinsă.')
    expect(s.status).toBe('idle')
  })

  test('assistant_unavailable shows a fixed alert and waits for turn.done', () => {
    const s = run(
      sent(T1, 'a'),
      ev({ type: 'error', turn_id: T1, code: 'assistant_unavailable', message: 'The assistant is unavailable right now.' }),
    )
    expect(s.alert).toBe('The assistant is unavailable right now. Try again in a moment.')
    expect(s.status).toBe('thinking')
    expect(reduce(s, ev({ type: 'agent.turn.done', turn_id: T1, status: 'error' })).status).toBe('idle')
  })

  test('an error without a turn id shows a generic alert and ends thinking', () => {
    const s = run(sent(T1, 'a'), ev({ type: 'error', code: 'invalid_message', message: 'Invalid message.' }))
    expect(s.alert).toBe('Something went wrong. Try again.')
    expect(s.status).toBe('idle')
  })

  test('connection.lost ends the turn with an alert; the next utterance clears it', () => {
    const s = run(sent(T1, 'a'), { type: 'event', event: { type: 'connection.lost', turn_id: T1 } })
    expect(s.alert).toBe('Connection lost. Send your message again.')
    expect(s.status).toBe('idle')
    expect(reduce(s, sent(T2, 'b')).alert).toBeNull()
  })
})
