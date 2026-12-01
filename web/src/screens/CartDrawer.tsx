// The cart drawer (DS-shopy-assistant-cart), read-only (GH-40 A6): lines, quantities and the
// server's totals. Quantity controls, Remove and Undo wait for the cart REST routes.
// Server strings render as React text (PATTERN-009).
import { useEffect, useRef, type KeyboardEvent } from 'react'
import { formatPrice } from '../lib/format.ts'
import type { Cart } from '../lib/ws/protocol.ts'
import './CartDrawer.css'

export type CartDrawerProps = {
  cart: Cart | null
  onClose: () => void
  /** false: the "Set up Face ID" notice; null or true: nothing. */
  hasPasskey?: boolean | null
  navigate?: (path: string, replace?: boolean) => void
}

export function itemCount(cart: Cart | null): number {
  return cart ? cart.lines.reduce((n, l) => n + l.quantity, 0) : 0
}

export function CartDrawer({ cart, onClose, hasPasskey = null, navigate }: CartDrawerProps) {
  const titleRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => titleRef.current?.focus(), [])
  const count = itemCount(cart)
  const empty = cart === null || cart.lines.length === 0
  const title = empty ? 'Cart' : `Cart · ${count} ${count === 1 ? 'item' : 'items'}`

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === 'Escape') onClose()
  }

  return (
    <div className="overlay" onClick={onClose}>
      <div
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="cart-title"
        onKeyDown={onKeyDown}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sheet-head">
          <h2 id="cart-title" className="sheet-title" tabIndex={-1} ref={titleRef}>
            {title}
          </h2>
          <button type="button" className="close-btn" aria-label="Close cart" onClick={onClose}>
            ×
          </button>
        </div>
        {empty || cart === null ? (
          <div className="empty">
            <p className="empty-title">Your cart is empty.</p>
            <p className="muted">Ask the assistant for a product and it will add it here.</p>
            <button type="button" className="secondary-btn" onClick={onClose}>
              Back to the assistant
            </button>
          </div>
        ) : (
          <>
            <ul className="lines">
              {cart.lines.map((l) => (
                <li key={l.variant_id} className="line">
                  <span className="name" lang="ro">
                    {`${l.brand} · ${l.name}`}
                  </span>
                  <span className="each">{`${l.quantity} × ${formatPrice(l.unit_price_minor)}`}</span>
                  <span className="amount">{formatPrice(l.line_total_minor)}</span>
                </li>
              ))}
            </ul>
            <dl className="totals">
              <dt>Subtotal</dt>
              <dd>{formatPrice(cart.subtotal_minor)}</dd>
              <dt>Shipping</dt>
              <dd>{cart.shipping_minor === 0 ? 'Free' : formatPrice(cart.shipping_minor)}</dd>
              <dt className="total">Total</dt>
              <dd className="total">{formatPrice(cart.total_minor)}</dd>
            </dl>
            {hasPasskey === false && (
              <div className="alert info">
                <p>
                  <strong>Set up Face ID to place orders</strong> Every order is confirmed with Face ID.
                </p>
                <button type="button" className="link-btn" onClick={() => navigate?.('/onboarding')}>
                  Set up Face ID
                </button>
              </div>
            )}
            <p className="muted hint-line">Ask the assistant to place the order.</p>
          </>
        )}
      </div>
    </div>
  )
}
