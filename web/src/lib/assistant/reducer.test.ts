import { describe, expect, test } from 'vitest'
import { initialState, reduce, type AssistantAction, type AssistantState } from './reducer.ts'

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

const line = { variant_id: 31, product_id: 12, name: 'Hanorac', brand: 'Nike', attributes: { size: 'S' }, quantity: 1, unit_price_minor: 24999, line_total_minor: 24999 }
const cart = { lines: [line], subtotal_minor: 24999, shipping_minor: 0, total_minor: 24999 }
const proposal = {
  id: 7,
  status: 'PROPOSED',
  lines: [line],
  subtotal_minor: 24999,
  shipping_minor: 0,
  total_minor: 24999,
  address: { label: 'Acasă', full_name: 'Ana', phone: '1', street: 's', city: 'c', county: 'k', postal_code: '400001' },
  payment_method: { id: 3, brand: 'visa', last4: '4242' },
  summary_text: 'Comanda ta…',
  expires_at: '2026-11-30T16:25:00Z',
}
const proposed = (): AssistantState => run(sent(T1, 'da'), ev({ type: 'proposal.created', turn_id: T1, proposal }))
const act = (s: AssistantState, ...actions: AssistantAction[]) => actions.reduce(reduce, s)

describe('cart and proposal', () => {
  test('ui.cart_updated replaces the cart', () => {
    expect(initialState.cart).toBeNull()
    expect(run(sent(T1, 'x'), ev({ type: 'ui.cart_updated', turn_id: T1, cart })).cart).toEqual(cart)
  })

  test('proposal.created opens the proposal as proposed', () => {
    const p = proposed().proposal
    expect(p?.phase).toBe('proposed')
    expect(p?.proposal).toEqual(proposal)
    expect(p?.orderId).toBeNull()
  })

  test('a cancellation proposal keeps its kind and order id', () => {
    const s = run(sent(T1, 'x'), ev({ type: 'proposal.created', turn_id: T1, proposal: { ...proposal, kind: 'cancellation', order_id: 12 } }))
    expect(s.proposal?.proposal.kind).toBe('cancellation')
    expect(s.proposal?.orderId).toBe(12)
  })

  test('ambiguous, screen fallback, confirmation required', () => {
    let s = act(proposed(), sent(T2, 'poate'), ev({ type: 'proposal.ambiguous', turn_id: T2, proposal_id: 7, ambiguous_count: 1 }))
    expect(s.proposal?.phase).toBe('ambiguous')
    expect(s.proposal?.ambiguousCount).toBe(1)
    s = act(s, ev({ type: 'proposal.screen_fallback', turn_id: T2, proposal_id: 7 }))
    expect(s.proposal?.phase).toBe('screen_fallback')
    s = act(s, ev({ type: 'confirmation.required', turn_id: T2, proposal_id: 7, expires_at: '2026-11-30T16:26:00Z' }))
    expect(s.proposal?.phase).toBe('awaiting_biometric')
    expect(s.proposal?.expiresAt).toBe('2026-11-30T16:26:00Z')
  })

  test('events for another proposal are ignored', () => {
    const s = act(proposed(), ev({ type: 'proposal.expired', turn_id: T1, proposal_id: 99 }))
    expect(s.proposal?.phase).toBe('proposed')
  })

  test('invalidated keeps the changes; expired', () => {
    const changes = [{ variant_id: 31, name: 'Hanorac', field: 'price', was: 1, now: 2 }]
    expect(act(proposed(), ev({ type: 'proposal.invalidated', turn_id: T1, proposal_id: 7, changes })).proposal).toMatchObject({
      phase: 'invalidated',
      changes,
    })
    expect(act(proposed(), ev({ type: 'proposal.expired', turn_id: T1, proposal_id: 7 })).proposal?.phase).toBe('expired')
  })

  test('REST: screen-confirm, verifying, succeeded → placing, then order.placed', () => {
    let s = act(proposed(), { type: 'proposal.screen_confirmed', proposalId: 7, expiresAt: '2026-11-30T16:27:00Z' })
    expect(s.proposal).toMatchObject({ phase: 'awaiting_biometric', expiresAt: '2026-11-30T16:27:00Z' })
    s = act(s, { type: 'proposal.verifying', proposalId: 7 })
    expect(s.proposal?.phase).toBe('verifying')
    s = act(s, { type: 'proposal.verified', proposalId: 7, result: { proposal_id: 7, status: 'PLACING', order_id: 12, payment: { status: 'succeeded' } } })
    expect(s.proposal).toMatchObject({ phase: 'placing', orderId: 12 })
    s = act(s, ev({ type: 'order.placed', order_id: 12, status: 'PLACED', total_minor: 24999 }))
    expect(s.proposal?.phase).toBe('placed')
  })

  test('order.placed before the verify answer still ends placed', () => {
    let s = act(proposed(), { type: 'proposal.verifying', proposalId: 7 })
    s = act(s, ev({ type: 'order.placed', order_id: 12, status: 'PLACED', total_minor: 24999 }))
    s = act(s, { type: 'proposal.verified', proposalId: 7, result: { proposal_id: 7, status: 'PLACING', order_id: 12, payment: { status: 'succeeded' } } })
    expect(s.proposal?.phase).toBe('placed')
  })

  test('requires_action keeps the client secret; payment failed', () => {
    const s = act(proposed(), {
      type: 'proposal.verified',
      proposalId: 7,
      result: { proposal_id: 7, status: 'PLACING', order_id: 12, payment: { status: 'requires_action', client_secret: 'pi_s' } },
    })
    expect(s.proposal).toMatchObject({ phase: 'requires_action', clientSecret: 'pi_s' })
    expect(act(s, ev({ type: 'order.payment_failed', order_id: 12 })).proposal?.phase).toBe('payment_failed')
    const declined = act(proposed(), {
      type: 'proposal.verified',
      proposalId: 7,
      result: { proposal_id: 7, status: 'PAYMENT_FAILED', order_id: 12, payment: { status: 'declined' } },
    })
    expect(declined.proposal?.phase).toBe('payment_failed')
  })

  test('a cancellation verified → cancelled; order.cancelled too', () => {
    const c = run(sent(T1, 'x'), ev({ type: 'proposal.created', turn_id: T1, proposal: { ...proposal, kind: 'cancellation', order_id: 12 } }))
    expect(act(c, { type: 'proposal.verified', proposalId: 7, result: { proposal_id: 7, status: 'CANCELLED', order_id: 12, refund: { status: 'succeeded' } } }).proposal?.phase).toBe('cancelled')
    expect(act(c, ev({ type: 'order.cancelled', order_id: 12, status: 'CANCELLED', total_minor: 1 })).proposal?.phase).toBe('cancelled')
  })

  test('REST failures: 409s, other errors back to awaiting with the code', () => {
    const base = act(proposed(), { type: 'proposal.screen_confirmed', proposalId: 7, expiresAt: 'e' }, { type: 'proposal.verifying', proposalId: 7 })
    const changes = [{ field: 'payment_method' }]
    expect(act(base, { type: 'proposal.failed', proposalId: 7, code: 'proposal_invalidated', changes }).proposal).toMatchObject({ phase: 'invalidated', changes })
    expect(act(base, { type: 'proposal.failed', proposalId: 7, code: 'proposal_expired' }).proposal?.phase).toBe('expired')
    expect(act(base, { type: 'proposal.failed', proposalId: 7, code: 'cancelled' }).proposal).toMatchObject({ phase: 'awaiting_biometric', error: 'cancelled' })
    expect(act(base, { type: 'proposal.verifying', proposalId: 7 }).proposal?.error).toBeNull()
  })

  test('dismissed closes the sheet locally', () => {
    expect(act(proposed(), { type: 'proposal.dismissed' }).proposal).toBeNull()
  })

  test('order events with no proposal change nothing', () => {
    const s = run(ev({ type: 'order.placed', order_id: 12, status: 'PLACED', total_minor: 1 }))
    expect(s).toEqual(initialState)
  })
})
