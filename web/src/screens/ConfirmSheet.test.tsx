import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import type { Api, VerifyResult } from '../lib/api.ts'
import type { AssistantAction, ProposalState } from '../lib/assistant/reducer.ts'
import { ApiError } from '../lib/http.ts'
import type { StripeClient } from '../lib/stripe.ts'
import type { Proposal } from '../lib/ws/protocol.ts'
import { ConfirmSheet } from './ConfirmSheet.tsx'

const flush = () => act(() => new Promise<void>((r) => setTimeout(r, 0)))
const FUTURE = new Date(Date.now() + 4 * 60_000 + 15_000).toISOString()
const XSS = '<img src=x onerror=alert(1)>'

const proposal = (over: Partial<Proposal> = {}): Proposal => ({
  id: 7,
  status: 'PROPOSED',
  lines: [
    { variant_id: 1, product_id: 1, name: 'Detergent', brand: 'Ariel', attributes: {}, quantity: 1, unit_price_minor: 5499, line_total_minor: 5499 },
  ],
  subtotal_minor: 5499,
  shipping_minor: 1999,
  total_minor: 7498,
  address: { label: null, full_name: 'Ana Pop', phone: '0700', street: 'Str. Lalelelor 12', city: 'Cluj-Napoca', county: 'Cluj', postal_code: '400123' },
  payment_method: { id: 3, brand: 'visa', last4: '4242' },
  summary_text: `Comanda ta ${XSS}. Confirmi comanda?`,
  expires_at: FUTURE,
  ...over,
})

const ps = (over: Partial<ProposalState> = {}): ProposalState => ({
  proposal: proposal(),
  phase: 'proposed',
  ambiguousCount: 0,
  expiresAt: FUTURE,
  changes: [],
  orderId: null,
  clientSecret: null,
  error: null,
  ...over,
})

let api: Api
let dispatch: ReturnType<typeof vi.fn<(a: AssistantAction) => void>>
let navigate: ReturnType<typeof vi.fn<(path: string) => void>>
let stripe: StripeClient
const placing: VerifyResult = { proposal_id: 7, status: 'PLACING', order_id: 42, payment: { status: 'succeeded' } }

function stubWebAuthn(get: () => Promise<unknown>) {
  ;(globalThis as Record<string, unknown>).PublicKeyCredential = {
    parseCreationOptionsFromJSON: (o: unknown) => o,
    parseRequestOptionsFromJSON: (o: unknown) => o,
  }
  Object.defineProperty(navigator, 'credentials', { configurable: true, value: { get, create: vi.fn() } })
}

beforeEach(() => {
  api = {
    screenConfirm: vi.fn(async () => ({ proposal_id: 7, status: 'AWAITING_BIOMETRIC', expires_at: FUTURE })),
    proposalWebauthnOptions: vi.fn(async () => ({ challenge: 'c' })),
    proposalWebauthnVerify: vi.fn(async () => placing),
  } as unknown as Api
  dispatch = vi.fn()
  navigate = vi.fn()
  stripe = {
    available: true,
    load: vi.fn(),
    confirmSetup: vi.fn(),
    handleNextAction: vi.fn(async () => ({ status: 'processing' })),
  } as unknown as StripeClient
  stubWebAuthn(async () => ({ toJSON: () => ({ id: 'cred' }) }))
})
afterEach(() => {
  cleanup()
  delete (globalThis as Record<string, unknown>).PublicKeyCredential
})

function renderSheet(state: ProposalState, hasPasskey: boolean | null = true) {
  return render(<ConfirmSheet state={state} dispatch={dispatch} api={api} stripe={stripe} navigate={navigate} hasPasskey={hasPasskey} />)
}

describe('confirm sheet', () => {
  test('proposed: lines, totals, card, address, server summary as text, timer, note; focus on the title', () => {
    renderSheet(ps())
    const title = screen.getByRole('heading', { name: 'Confirm your order' })
    expect(document.activeElement).toBe(title)
    expect(screen.getByRole('dialog', { name: 'Confirm your order' })).toBeDefined()
    expect(screen.getByText('Ariel · Detergent')).toBeDefined()
    expect(screen.getByText('74.98 RON')).toBeDefined()
    expect(screen.getByText('Visa •••• 4242')).toBeDefined()
    expect(screen.getByText('Ana Pop · Str. Lalelelor 12, Cluj-Napoca, Cluj 400123')).toBeDefined()
    expect(screen.getByText(`Comanda ta ${XSS}. Confirmi comanda?`)).toBeDefined()
    expect(document.querySelector('img')).toBeNull()
    expect(screen.getByText(/Expires in 4:1\d/)).toBeDefined()
    expect(screen.getByText("Say 'nu' to cancel")).toBeDefined()
  })

  test('Confirm runs screen-confirm, Face ID and verify', async () => {
    renderSheet(ps())
    fireEvent.click(screen.getByRole('button', { name: 'Confirm with Face ID' }))
    await flush()
    expect(api.screenConfirm).toHaveBeenCalledWith(7)
    expect(api.proposalWebauthnOptions).toHaveBeenCalledWith(7)
    expect(api.proposalWebauthnVerify).toHaveBeenCalledWith(7, { id: 'cred' })
    expect(dispatch).toHaveBeenCalledWith({ type: 'proposal.screen_confirmed', proposalId: 7, expiresAt: FUTURE })
    expect(dispatch).toHaveBeenCalledWith({ type: 'proposal.verifying', proposalId: 7 })
    expect(dispatch).toHaveBeenCalledWith({ type: 'proposal.verified', proposalId: 7, result: placing })
  })

  test('after confirmation.required the screen-confirm step is skipped', async () => {
    renderSheet(ps({ phase: 'awaiting_biometric' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm with Face ID' }))
    await flush()
    expect(api.screenConfirm).not.toHaveBeenCalled()
    expect(api.proposalWebauthnVerify).toHaveBeenCalled()
  })

  test('a cancelled Face ID prompt and a 409 become failed actions', async () => {
    stubWebAuthn(async () => {
      throw new DOMException('no', 'NotAllowedError')
    })
    renderSheet(ps({ phase: 'awaiting_biometric' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm with Face ID' }))
    await flush()
    expect(dispatch).toHaveBeenCalledWith({ type: 'proposal.failed', proposalId: 7, code: 'cancelled' })
    cleanup()
    const changes = [{ field: 'price', name: 'Detergent', was: 5499, now: 5249 }]
    api.proposalWebauthnOptions = vi.fn(async () => {
      throw new ApiError(409, 'proposal_invalidated', 'x', [], changes)
    })
    renderSheet(ps({ phase: 'awaiting_biometric' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm with Face ID' }))
    await flush()
    expect(dispatch).toHaveBeenCalledWith({ type: 'proposal.failed', proposalId: 7, code: 'proposal_invalidated', changes })
  })

  test('Face ID failed shows the notice and Try Face ID again', () => {
    renderSheet(ps({ phase: 'awaiting_biometric', error: 'cancelled' }))
    expect(screen.getByText('Face ID didn’t confirm')).toBeDefined()
    expect(screen.getByRole('button', { name: 'Try Face ID again' })).toBeDefined()
  })

  test('ambiguous and screen fallback notices', () => {
    renderSheet(ps({ phase: 'ambiguous', ambiguousCount: 1 }))
    expect(screen.getByText('That wasn’t a clear yes')).toBeDefined()
    expect(screen.getByText(/1 of 2 tries left by voice/)).toBeDefined()
    cleanup()
    renderSheet(ps({ phase: 'screen_fallback' }))
    expect(screen.getByRole('heading', { name: 'Confirm on screen' })).toBeDefined()
    expect(screen.getByText(/no longer confirms this order/)).toBeDefined()
  })

  test('Cancel dispatches proposal.dismissed; disabled while placing', () => {
    renderSheet(ps())
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(dispatch).toHaveBeenCalledWith({ type: 'proposal.dismissed' })
    cleanup()
    renderSheet(ps({ phase: 'placing', orderId: 42 }))
    expect(screen.getByRole('heading', { name: 'Placing your order' })).toBeDefined()
    expect((screen.getByRole('button', { name: 'Cancel' }) as HTMLButtonElement).disabled).toBe(true)
  })

  test('requires_action runs handleNextAction once', async () => {
    renderSheet(ps({ phase: 'requires_action', orderId: 42, clientSecret: 'pi_secret' }))
    await flush()
    expect(screen.getByRole('heading', { name: 'Your bank needs to check this payment' })).toBeDefined()
    expect(stripe.handleNextAction).toHaveBeenCalledTimes(1)
    expect(stripe.handleNextAction).toHaveBeenCalledWith('pi_secret')
  })

  test('placed: View order and Done', () => {
    renderSheet(ps({ phase: 'placed', orderId: 42 }))
    expect(screen.getByRole('heading', { name: 'Order placed' })).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'View order' }))
    expect(navigate).toHaveBeenCalledWith('/orders/42')
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    expect(dispatch).toHaveBeenCalledWith({ type: 'proposal.dismissed' })
  })

  test('payment failed, invalidated and expired', () => {
    renderSheet(ps({ phase: 'payment_failed', orderId: 42 }))
    expect(screen.getByRole('heading', { name: 'Payment didn’t go through' })).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Open Settings' }))
    expect(navigate).toHaveBeenCalledWith('/settings')
    cleanup()
    renderSheet(
      ps({
        phase: 'invalidated',
        changes: [
          { field: 'price', variant_id: 1, name: 'Detergent', was: 5499, now: 5249 },
          { field: 'stock', variant_id: 2, name: 'Balsam' },
        ],
      }),
    )
    expect(screen.getByRole('heading', { name: 'Your order changed' })).toBeDefined()
    expect(screen.getByText('Detergent: price 54.99 RON → 52.49 RON')).toBeDefined()
    expect(screen.getByText('Balsam: stock changed')).toBeDefined()
    cleanup()
    renderSheet(ps({ phase: 'expired' }))
    expect(screen.getByRole('heading', { name: 'This order expired' })).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(dispatch).toHaveBeenCalledWith({ type: 'proposal.dismissed' })
  })

  test('without a passkey: blocked at checkout, linking to onboarding', () => {
    renderSheet(ps(), false)
    expect(screen.queryByRole('button', { name: 'Confirm with Face ID' })).toBeNull()
    expect(screen.getByText('Set up Face ID to place this order')).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Set up Face ID' }))
    expect(navigate).toHaveBeenCalledWith('/onboarding')
  })

  test('cancellation variant', () => {
    renderSheet(ps({ proposal: proposal({ kind: 'cancellation', order_id: 42 }), orderId: 42 }))
    expect(screen.getByRole('heading', { name: 'Cancel order #42?' })).toBeDefined()
    expect(screen.getByRole('button', { name: 'Cancel order with Face ID' })).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Keep order' }))
    expect(dispatch).toHaveBeenCalledWith({ type: 'proposal.dismissed' })
    cleanup()
    renderSheet(ps({ proposal: proposal({ kind: 'cancellation', order_id: 42 }), orderId: 42, phase: 'cancelled' }))
    expect(screen.getByRole('heading', { name: 'Order cancelled' })).toBeDefined()
  })
})
