// One order (DS-shopy-order-detail): GET /me/orders/{id}; 404 for a missing or foreign order.
// No cancel button: the voice hint names the phrase (D-017). Server strings are React text (PATTERN-009).
import { useCallback, useEffect, useState } from 'react'
import type { Api, OrderDetail } from '../lib/api.ts'
import { formatPrice } from '../lib/format.ts'
import { ApiError } from '../lib/http.ts'
import { addressLabel, cardLabel } from './ConfirmSheet.tsx'
import { formatDay, StatusBadge } from './OrdersScreen.tsx'
import { Header } from './Header.tsx'
import './OrdersScreen.css'

export type OrderDetailScreenProps = { api: Api; orderId: number; navigate: (path: string, replace?: boolean) => void }

type Load = { kind: 'loading' } | { kind: 'error' } | { kind: 'missing' } | { kind: 'ok'; order: OrderDetail }

function StatusNotice({ order, navigate }: { order: OrderDetail; navigate: OrderDetailScreenProps['navigate'] }) {
  switch (order.status) {
    case 'PLACED':
      return (
        <div className="alert info">
          <strong>To cancel, ask the assistant</strong>
          <p lang="ro">{`Say “anulează comanda ${order.id}”. You can cancel until the order ships.`}</p>
        </div>
      )
    case 'PLACING':
      return <p className="muted">Your payment is being processed. This page updates when it finishes.</p>
    case 'PAYMENT_FAILED':
      return (
        <div className="alert" role="alert">
          <strong>The payment didn’t go through</strong>
          <p>Nothing was shipped and the items were released. Check your card in Settings, then ask the assistant to order again.</p>
          <button type="button" className="link-btn" onClick={() => navigate('/settings')}>
            Open Settings
          </button>
        </div>
      )
    case 'SHIPPED':
    case 'DELIVERED':
      return <p className="muted">Shipped orders can’t be cancelled.</p>
    case 'CANCELLED':
      return <p className="muted">The refund is on its way; your bank decides when it shows.</p>
    default:
      return null
  }
}

export function OrderDetailScreen({ api, orderId, navigate }: OrderDetailScreenProps) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' })

  const fetchOrder = useCallback(() => {
    setLoad({ kind: 'loading' })
    api.getOrder(orderId).then(
      (order) => setLoad({ kind: 'ok', order }),
      (error) => setLoad(error instanceof ApiError && error.status === 404 ? { kind: 'missing' } : { kind: 'error' }),
    )
  }, [api, orderId])

  useEffect(fetchOrder, [fetchOrder])

  return (
    <div className="shell">
      <Header navigate={navigate} />
    <main data-testid="order-detail-screen" className="orders">
      <nav className="crumbs" aria-label="Breadcrumb">
        <button type="button" className="link-btn" onClick={() => navigate('/orders')}>
          Orders
        </button>
        <span aria-hidden="true"> / </span>
        <span>{`#${orderId}`}</span>
      </nav>
      {load.kind === 'loading' && (
        <p className="muted" role="status">
          Loading order…
        </p>
      )}
      {load.kind === 'error' && (
        <div className="alert" role="alert">
          <p>Couldn’t load this order. Check your connection and try again.</p>
          <button type="button" className="link-btn" onClick={fetchOrder}>
            Try again
          </button>
        </div>
      )}
      {load.kind === 'missing' && (
        <div className="empty">
          <p className="empty-title">We couldn’t find this order.</p>
          <p className="muted">It may belong to another account, or the link is wrong.</p>
          <button type="button" className="link-btn" onClick={() => navigate('/orders')}>
            Back to orders
          </button>
        </div>
      )}
      {load.kind === 'ok' && (
        <>
          <h1>{`Order #${load.order.id}`}</h1>
          <p className="muted">
            {`Placed on ${formatDay(load.order.placed_at ?? load.order.created_at)} · `}
            <StatusBadge status={load.order.status} />
          </p>
          <StatusNotice order={load.order} navigate={navigate} />
          <section className="detail-section" aria-labelledby="items-title">
            <h2 id="items-title">Items</h2>
            <ul className="detail-lines">
              {load.order.items.map((item) => (
                <li key={item.variant_id} className="detail-line">
                  <span className="name" lang="ro">
                    {item.name}
                  </span>
                  <span className="each">{`${item.quantity} × ${formatPrice(item.unit_price_minor)}`}</span>
                  <span>{formatPrice(item.quantity * item.unit_price_minor)}</span>
                </li>
              ))}
            </ul>
            <dl className="detail-kv">
              <dt>Subtotal</dt>
              <dd>{formatPrice(load.order.subtotal_minor)}</dd>
              <dt>Shipping</dt>
              <dd>{load.order.shipping_minor === 0 ? 'Free' : formatPrice(load.order.shipping_minor)}</dd>
              <dt className="total">Total</dt>
              <dd className="total">{formatPrice(load.order.total_minor)}</dd>
            </dl>
          </section>
          <section className="detail-section">
            <dl className="detail-kv">
              <dt>Deliver to</dt>
              <dd lang="ro">{`${addressLabel(load.order.address)} · ${load.order.address.phone}`}</dd>
              {load.order.payment_method && (
                <>
                  <dt>Paid with</dt>
                  <dd>{cardLabel(load.order.payment_method)}</dd>
                </>
              )}
              <dt>Delivery estimate</dt>
              <dd>{load.order.delivery_estimate}</dd>
            </dl>
          </section>
        </>
      )}
    </main>
    </div>
  )
}
