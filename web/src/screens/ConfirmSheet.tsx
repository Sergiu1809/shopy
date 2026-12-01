// The confirmation sheet (DS-shopy-confirm-sheet, D-012..D-017): every proposal state, the order and
// the cancellation variant. Flow (GH-40 plan, W2): screen-confirm (skipped once the server is
// awaiting Face ID) → webauthn options → assert → verify; REST outcomes are reducer actions.
// Cancel closes locally; the proposal expires server-side (A7). Server strings are React text (PATTERN-009).
import { useEffect, useRef, useState, type Dispatch, type KeyboardEvent } from 'react'
import type { Address, Api } from '../lib/api.ts'
import type { AssistantAction, ProposalState } from '../lib/assistant/reducer.ts'
import { formatPrice } from '../lib/format.ts'
import { ApiError } from '../lib/http.ts'
import type { StripeClient } from '../lib/stripe.ts'
import { assert, WebAuthnCancelled } from '../lib/webauthn/index.ts'
import type { ProposalChange } from '../lib/ws/protocol.ts'
import './CartDrawer.css'
import './ConfirmSheet.css'

export type ConfirmSheetProps = {
  state: ProposalState
  dispatch: Dispatch<AssistantAction>
  api: Api
  stripe?: StripeClient
  navigate?: (path: string, replace?: boolean) => void
  /** false: blocked at checkout (no passkey); null: unknown, the server decides. */
  hasPasskey: boolean | null
}

const CONFIRMABLE = new Set(['proposed', 'ambiguous', 'screen_fallback', 'awaiting_biometric'])

export function cardLabel(card: { brand: string; last4: string }): string {
  return `${card.brand.charAt(0).toUpperCase()}${card.brand.slice(1)} •••• ${card.last4}`
}

export function addressLabel(a: Address): string {
  return `${a.full_name} · ${a.street}, ${a.city}, ${a.county} ${a.postal_code}`
}

function changeLabel(c: ProposalChange): string {
  const who = c.name ?? 'An item'
  if (c.field === 'price' && typeof c.was === 'number' && typeof c.now === 'number') {
    return `${who}: price ${formatPrice(c.was)} → ${formatPrice(c.now)}`
  }
  return `${who}: ${c.field} changed`
}

function remaining(expiresAt: string, now: number): number {
  return Math.max(0, Math.floor((Date.parse(expiresAt) - now) / 1000))
}

function Timer({ expiresAt }: { expiresAt: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const left = remaining(expiresAt, now)
  const text = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`
  return <p className={left < 60 ? 'timer low' : 'timer'}>{`Expires in ${text}`}</p>
}

export function ConfirmSheet({ state, dispatch, api, stripe, navigate, hasPasskey }: ConfirmSheetProps) {
  const { proposal, phase } = state
  const id = proposal.id
  const cancellation = proposal.kind === 'cancellation'
  const titleRef = useRef<HTMLHeadingElement>(null)
  const nextActionFor = useRef<string | null>(null)
  const [bankError, setBankError] = useState<string | null>(null)

  useEffect(() => titleRef.current?.focus(), [phase])

  useEffect(() => {
    if (phase !== 'requires_action' || !state.clientSecret || !stripe) return
    if (nextActionFor.current === state.clientSecret) return
    nextActionFor.current = state.clientSecret
    stripe.handleNextAction(state.clientSecret).then(
      (r) => {
        if ('error' in r) setBankError(r.error)
      },
      () => setBankError('Something went wrong with the card. Try again.'),
    )
  }, [phase, state.clientSecret, stripe])

  const dismiss = () => dispatch({ type: 'proposal.dismissed' })
  const busy = phase === 'verifying' || phase === 'placing'
  const confirmable = CONFIRMABLE.has(phase)
  const blocked = confirmable && hasPasskey === false

  async function confirm() {
    try {
      if (phase !== 'awaiting_biometric') {
        const r = await api.screenConfirm(id)
        dispatch({ type: 'proposal.screen_confirmed', proposalId: id, expiresAt: r.expires_at })
      }
      dispatch({ type: 'proposal.verifying', proposalId: id })
      const options = await api.proposalWebauthnOptions(id)
      const assertion = await assert(options)
      const result = await api.proposalWebauthnVerify(id, assertion)
      dispatch({ type: 'proposal.verified', proposalId: id, result })
    } catch (error) {
      if (error instanceof ApiError) {
        dispatch({
          type: 'proposal.failed',
          proposalId: id,
          code: error.code,
          ...(error.changes !== undefined ? { changes: error.changes } : {}),
        })
      } else if (error instanceof WebAuthnCancelled) {
        dispatch({ type: 'proposal.failed', proposalId: id, code: 'cancelled' })
      } else {
        dispatch({ type: 'proposal.failed', proposalId: id, code: 'error' })
      }
    }
  }

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === 'Escape' && !busy && phase !== 'requires_action') dismiss()
  }

  const orderRef = `#${state.orderId ?? proposal.order_id ?? ''}`
  let title: string
  switch (phase) {
    case 'screen_fallback':
      title = cancellation ? 'Cancel on screen' : 'Confirm on screen'
      break
    case 'verifying':
    case 'placing':
      title = cancellation ? 'Cancelling your order' : 'Placing your order'
      break
    case 'requires_action':
      title = 'Your bank needs to check this payment'
      break
    case 'placed':
      title = 'Order placed'
      break
    case 'payment_failed':
      title = 'Payment didn’t go through'
      break
    case 'invalidated':
      title = 'Your order changed'
      break
    case 'expired':
      title = cancellation ? 'This cancellation expired' : 'This order expired'
      break
    case 'cancelled':
      title = 'Order cancelled'
      break
    default:
      title = cancellation ? `Cancel order ${orderRef}?` : 'Confirm your order'
  }

  const showDetails = confirmable || busy
  const confirmText = state.error ? 'Try Face ID again' : cancellation ? 'Cancel order with Face ID' : 'Confirm with Face ID'
  const cancelText = cancellation ? 'Keep order' : 'Cancel'

  return (
    <div className="overlay">
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title" onKeyDown={onKeyDown}>
        <div className="sheet-head">
          <h2 id="sheet-title" className="sheet-title" tabIndex={-1} ref={titleRef}>
            {title}
          </h2>
        </div>

        {phase === 'proposed' && (
          <p className="muted sheet-sub">{`Say “da” or tap ${cancellation ? 'the button' : 'Confirm'}. Face ID is always the last step.`}</p>
        )}
        {phase === 'ambiguous' && (
          <div className="alert warning" role="status">
            <strong>That wasn’t a clear yes</strong>
            <p>{`Say “da” to confirm, or tap the button. ${Math.max(0, 2 - state.ambiguousCount)} of 2 tries left by voice.`}</p>
          </div>
        )}
        {phase === 'screen_fallback' && (
          <div className="alert info" role="status">
            <p>
              {cancellation
                ? 'A spoken “da” no longer cancels this order. Tap the button, or keep the order.'
                : 'I didn’t get a clear answer twice, so a spoken “da” no longer confirms this order. Tap Confirm with Face ID, or Cancel.'}
            </p>
          </div>
        )}
        {confirmable && state.error && (
          <div className="alert" role="alert">
            <strong>Face ID didn’t confirm</strong>
            <p>{`Nothing was ${cancellation ? 'cancelled' : 'ordered'}. Try Face ID again, or ${cancellation ? 'keep the order' : 'cancel'}.`}</p>
          </div>
        )}

        {showDetails && (
          <>
            {proposal.lines.length > 0 && (
              <ul className="lines">
                {proposal.lines.map((l) => (
                  <li key={l.variant_id} className="line">
                    <span className="name" lang="ro">
                      {`${l.brand} · ${l.name}`}
                    </span>
                    <span className="each">{`${l.quantity} × ${formatPrice(l.unit_price_minor)}`}</span>
                    <span className="amount">{formatPrice(l.line_total_minor)}</span>
                  </li>
                ))}
              </ul>
            )}
            <dl className="totals">
              <dt>Subtotal</dt>
              <dd>{formatPrice(proposal.subtotal_minor)}</dd>
              <dt>Shipping</dt>
              <dd>{proposal.shipping_minor === 0 ? 'Free' : formatPrice(proposal.shipping_minor)}</dd>
              <dt className="total">{cancellation ? 'Refund' : 'Total'}</dt>
              <dd className="total">{formatPrice(proposal.total_minor)}</dd>
            </dl>
            <dl className="kv">
              {proposal.payment_method && (
                <>
                  <dt>{cancellation ? 'Refund to' : 'Pay with'}</dt>
                  <dd>{cardLabel(proposal.payment_method)}</dd>
                </>
              )}
              {proposal.address && !cancellation && (
                <>
                  <dt>Deliver to</dt>
                  <dd lang="ro">{addressLabel(proposal.address)}</dd>
                </>
              )}
            </dl>
            <p className="server" lang="ro">
              {proposal.summary_text}
            </p>
            {phase !== 'placing' && phase !== 'verifying' && <Timer expiresAt={state.expiresAt} />}
          </>
        )}

        {blocked && (
          <div className="alert info">
            <strong>Set up Face ID to place this order</strong>
            <p>Your cart is saved. After this step, ask the assistant to place the order again.</p>
            <button type="button" className="primary-btn" onClick={() => navigate?.('/onboarding')}>
              Set up Face ID
            </button>
          </div>
        )}

        {phase === 'requires_action' && (
          <>
            <p className="muted sheet-sub">Follow the steps from your bank. Your order is waiting.</p>
            {bankError && (
              <div className="alert" role="alert">
                <p>{bankError}</p>
              </div>
            )}
            <dl className="totals">
              <dt className="total">Total</dt>
              <dd className="total">{formatPrice(proposal.total_minor)}</dd>
            </dl>
          </>
        )}

        {phase === 'placed' && (
          <>
            <p role="status">{`Order ${orderRef} is placed. We sent the details to your email.`}</p>
            <dl className="totals">
              <dt className="total">Total paid</dt>
              <dd className="total">{formatPrice(proposal.total_minor)}</dd>
            </dl>
          </>
        )}
        {phase === 'cancelled' && (
          <p role="status">{`Order ${orderRef} is cancelled. The refund is on its way; your bank decides when it shows.`}</p>
        )}
        {phase === 'payment_failed' && (
          <div className="alert" role="alert">
            <strong>{proposal.payment_method ? `${cardLabel(proposal.payment_method)} was declined` : 'The card was declined'}</strong>
            <p>
              The order wasn’t placed and the items are back in stock. Add or choose another card in Settings, then ask the
              assistant to try again.
            </p>
          </div>
        )}
        {phase === 'invalidated' && (
          <>
            <div className="alert warning" role="alert">
              <strong>Prices or stock changed before you confirmed</strong>
              <p>Nothing was ordered.</p>
            </div>
            {state.changes.length > 0 && (
              <ul className="changes">
                {state.changes.map((c, i) => (
                  <li key={`${c.variant_id ?? i}-${c.field}`} lang="ro">
                    {changeLabel(c)}
                  </li>
                ))}
              </ul>
            )}
            <p className="muted">The assistant will offer a new order with today’s prices.</p>
          </>
        )}
        {phase === 'expired' && (
          <div className="alert info" role="status">
            <strong>Not confirmed within 5 minutes</strong>
            <p>{`Nothing was ${cancellation ? 'cancelled' : 'ordered'}. Ask the assistant when you’re ready and it will prepare it again.`}</p>
          </div>
        )}

        <div className="actions">
          {confirmable && !blocked && (
            <button type="button" className={cancellation ? 'primary-btn danger' : 'primary-btn'} onClick={confirm}>
              {confirmText}
            </button>
          )}
          {busy && (
            <button type="button" className="primary-btn" aria-disabled="true">
              <span className="spinner" aria-hidden="true" />
              {phase === 'verifying' ? 'Waiting for Face ID…' : cancellation ? 'Cancelling…' : 'Placing your order…'}
            </button>
          )}
          {(confirmable || busy) && (
            <button type="button" className="secondary-btn" onClick={dismiss} disabled={phase === 'placing'}>
              {cancelText}
            </button>
          )}
          {(phase === 'placed' || phase === 'cancelled') && (
            <>
              <button type="button" className="primary-btn" onClick={() => navigate?.(`/orders/${state.orderId ?? ''}`)}>
                View order
              </button>
              <button type="button" className="secondary-btn" onClick={dismiss}>
                Done
              </button>
            </>
          )}
          {phase === 'payment_failed' && (
            <button type="button" className="primary-btn" onClick={() => navigate?.('/settings')}>
              Open Settings
            </button>
          )}
          {(phase === 'payment_failed' || phase === 'invalidated' || phase === 'expired') && (
            <button type="button" className="secondary-btn" onClick={dismiss}>
              Close
            </button>
          )}
        </div>
        {(confirmable || busy) && <p className="muted note">Say 'nu' to cancel</p>}
      </div>
    </div>
  )
}
