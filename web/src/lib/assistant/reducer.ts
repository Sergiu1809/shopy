// The assistant screen state (A6, A7): one pure reducer over the client's events.
// Events of a turn other than the current one are ignored; order.* events have no turn and
// are matched to the open proposal by order id (GH-40 A5). REST outcomes are actions too.
import type { VerifyResult } from '../api.ts'
import type { ClientEvent } from '../ws/assistantClient.ts'
import type { Cart, ProductCard, ProductImage, Proposal, ProposalChange } from '../ws/protocol.ts'

export type Message = { id: string; role: 'user' | 'assistant' | 'limit'; text: string }
export type ImageGroup = { product_id: number; images: ProductImage[] }

export type ProposalPhase =
  | 'proposed'
  | 'ambiguous'
  | 'screen_fallback'
  | 'awaiting_biometric'
  | 'verifying'
  | 'placing'
  | 'requires_action'
  | 'placed'
  | 'payment_failed'
  | 'invalidated'
  | 'expired'
  | 'cancelled'

export type ProposalState = {
  proposal: Proposal
  phase: ProposalPhase
  ambiguousCount: number
  expiresAt: string
  changes: ProposalChange[]
  /** Set by the verify answer, or from a cancellation proposal's order_id. */
  orderId: number | null
  /** The PaymentIntent secret for handleNextAction (requires_action). */
  clientSecret: string | null
  /** The last REST error code while confirming ('cancelled' for a dismissed Face ID prompt), else null. */
  error: string | null
}

type OrderOutcome = 'placed' | 'payment_failed' | 'cancelled'

export type AssistantState = {
  status: 'idle' | 'thinking'
  turnId: string | null
  messages: Message[]
  products: ProductCard[]
  images: ImageGroup[]
  lastReply: string
  alert: string | null
  cart: Cart | null
  proposal: ProposalState | null
  /** Order events seen this session, so a webhook that beats the verify answer still counts. */
  orderOutcomes: Record<number, OrderOutcome>
}

export type AssistantAction =
  | { type: 'sent'; turnId: string; text: string }
  | { type: 'event'; event: ClientEvent }
  /** POST screen-confirm answered AWAITING_BIOMETRIC. */
  | { type: 'proposal.screen_confirmed'; proposalId: number; expiresAt: string }
  /** The Face ID step started (options + assert + verify); clears the last error. */
  | { type: 'proposal.verifying'; proposalId: number }
  /** POST webauthn/verify answered. */
  | { type: 'proposal.verified'; proposalId: number; result: VerifyResult }
  /** A REST step failed: 409 proposal_invalidated/proposal_expired end the proposal; any other code
   * (ApiError.code, or 'cancelled' for WebAuthnCancelled) returns to awaiting_biometric with error set. */
  | { type: 'proposal.failed'; proposalId: number; code: string; changes?: ProposalChange[] }
  /** Sheet Cancel: closed locally, the proposal expires server-side (A7). */
  | { type: 'proposal.dismissed' }
  /** D-026: New chat; the screen starts empty. */
  | { type: 'new_chat' }

export const initialState: AssistantState = {
  status: 'idle',
  turnId: null,
  messages: [],
  products: [],
  images: [],
  lastReply: '',
  alert: null,
  cart: null,
  proposal: null,
  orderOutcomes: {},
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

function withProposal(state: AssistantState, id: number, patch: Partial<ProposalState>): AssistantState {
  if (state.proposal === null || state.proposal.proposal.id !== id) return state
  return { ...state, proposal: { ...state.proposal, ...patch } }
}

function verified(state: AssistantState, id: number, result: VerifyResult): AssistantState {
  const known = state.orderOutcomes[result.order_id]
  if ('refund' in result) return withProposal(state, id, { phase: 'cancelled', orderId: result.order_id, error: null })
  const base = { orderId: result.order_id, error: null }
  if (known) return withProposal(state, id, { ...base, phase: known })
  const payment = result.payment
  if (payment.status === 'requires_action') {
    return withProposal(state, id, { ...base, phase: 'requires_action', clientSecret: payment.client_secret })
  }
  if (payment.status === 'declined' || result.status === 'PAYMENT_FAILED') {
    return withProposal(state, id, { ...base, phase: 'payment_failed' })
  }
  return withProposal(state, id, { ...base, phase: 'placing' })
}

function orderEvent(state: AssistantState, orderId: number, outcome: OrderOutcome): AssistantState {
  if (state.proposal === null) return state
  const next = { ...state, orderOutcomes: { ...state.orderOutcomes, [orderId]: outcome } }
  if (state.proposal.orderId !== orderId) return next
  return { ...next, proposal: { ...state.proposal, phase: outcome } }
}

function proposalAction(state: AssistantState, action: Exclude<AssistantAction, { type: 'sent' } | { type: 'event' }>) {
  switch (action.type) {
    case 'proposal.screen_confirmed':
      return withProposal(state, action.proposalId, { phase: 'awaiting_biometric', expiresAt: action.expiresAt, error: null })
    case 'proposal.verifying':
      return withProposal(state, action.proposalId, { phase: 'verifying', error: null })
    case 'proposal.verified':
      return verified(state, action.proposalId, action.result)
    case 'proposal.failed':
      if (action.code === 'proposal_invalidated') {
        return withProposal(state, action.proposalId, { phase: 'invalidated', changes: action.changes ?? [] })
      }
      if (action.code === 'proposal_expired') return withProposal(state, action.proposalId, { phase: 'expired' })
      return withProposal(state, action.proposalId, { phase: 'awaiting_biometric', error: action.code })
    case 'proposal.dismissed':
      return { ...state, proposal: null }
    case 'new_chat':
      return initialState
  }
}

export function reduce(state: AssistantState, action: AssistantAction): AssistantState {
  if (action.type !== 'sent' && action.type !== 'event') return proposalAction(state, action)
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
  if (event.type === 'order.placed') return orderEvent(state, event.order_id, 'placed')
  if (event.type === 'order.payment_failed') return orderEvent(state, event.order_id, 'payment_failed')
  if (event.type === 'order.cancelled') return orderEvent(state, event.order_id, 'cancelled')
  if (event.type === 'conversation.history') {
    // D-026: only into an empty screen (a later reconnect sends it again).
    if (state.messages.length > 0) return state
    const messages = event.messages.map((m, i): Message => ({ id: `history-${i}`, role: m.role, text: m.text }))
    return { ...state, messages }
  }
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
    case 'transcript.final':
      return { ...state, messages: upsert(state.messages, { id: `${turnId}:user`, role: 'user', text: event.text }, false) }
    case 'agent.audio.chunk':
      return state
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
    case 'ui.cart_updated':
      return { ...state, cart: event.cart }
    case 'proposal.created':
      return {
        ...state,
        proposal: {
          proposal: event.proposal,
          phase: 'proposed',
          ambiguousCount: 0,
          expiresAt: event.proposal.expires_at,
          changes: [],
          orderId: event.proposal.kind === 'cancellation' ? (event.proposal.order_id ?? null) : null,
          clientSecret: null,
          error: null,
        },
      }
    case 'proposal.ambiguous':
      return withProposal(state, event.proposal_id, { phase: 'ambiguous', ambiguousCount: event.ambiguous_count })
    case 'proposal.screen_fallback':
      return withProposal(state, event.proposal_id, { phase: 'screen_fallback' })
    case 'confirmation.required':
      return withProposal(state, event.proposal_id, { phase: 'awaiting_biometric', expiresAt: event.expires_at })
    case 'proposal.invalidated':
      return withProposal(state, event.proposal_id, { phase: 'invalidated', changes: event.changes })
    case 'proposal.expired':
      return withProposal(state, event.proposal_id, { phase: 'expired' })
    case 'connection.lost':
      return { ...state, status: 'idle', turnId: null, alert: ALERTS.connection_lost }
  }
}
