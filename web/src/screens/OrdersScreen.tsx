// The orders list (DS-shopy-orders): newest first from GET /me/orders, a badge per status, each
// row opens the detail. No cancel button: cancellation is by voice (D-017).
import { useCallback, useEffect, useState } from 'react'
import type { Api, OrderStatus, OrderSummary } from '../lib/api.ts'
import { formatPrice } from '../lib/format.ts'
import { Header } from './Header.tsx'
import './OrdersScreen.css'

export type OrdersScreenProps = { api: Api; navigate: (path: string, replace?: boolean) => void }

const LABELS: Record<string, [string, string]> = {
  PLACING: ['Placing', 'placing'],
  PLACED: ['Placed', 'placed'],
  PAYMENT_FAILED: ['Payment failed', 'failed'],
  CANCELLING: ['Cancelling', 'placing'],
  CANCELLED: ['Cancelled', 'cancelled'],
  SHIPPED: ['Shipped', 'shipped'],
  DELIVERED: ['Delivered', 'placed'],
}

export function StatusBadge({ status }: { status: OrderStatus }) {
  const [label, tone] = LABELS[status] ?? [status, 'placing']
  return <span className={`badge ${tone}`}>{label}</span>
}

const day = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
export function formatDay(iso: string): string {
  return day.format(new Date(iso))
}

type Load = { kind: 'loading' } | { kind: 'error' } | { kind: 'ok'; orders: OrderSummary[] }

export function OrdersScreen({ api, navigate }: OrdersScreenProps) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' })

  const fetchOrders = useCallback(() => {
    setLoad({ kind: 'loading' })
    api.listOrders().then(
      (orders) => setLoad({ kind: 'ok', orders }),
      () => setLoad({ kind: 'error' }),
    )
  }, [api])

  useEffect(fetchOrders, [fetchOrders])

  return (
    <div className="shell">
      <Header navigate={navigate} />
    <main data-testid="orders-screen" className="orders">
      <nav className="crumbs" aria-label="Breadcrumb">
        <button type="button" className="link-btn" onClick={() => navigate('/app')}>
          Assistant
        </button>
        <span aria-hidden="true"> / </span>
        <span>Orders</span>
      </nav>
      <h1>Orders</h1>
      {load.kind === 'loading' && (
        <p className="muted" role="status">
          Loading orders…
        </p>
      )}
      {load.kind === 'error' && (
        <div className="alert" role="alert">
          <p>Couldn’t load your orders. Check your connection and try again.</p>
          <button type="button" className="link-btn" onClick={fetchOrders}>
            Try again
          </button>
        </div>
      )}
      {load.kind === 'ok' && load.orders.length === 0 && (
        <div className="empty">
          <p className="empty-title">No orders yet.</p>
          <p className="muted">Your orders appear here after you confirm one with Face ID.</p>
          <button type="button" className="link-btn" onClick={() => navigate('/app')}>
            Go to the assistant
          </button>
        </div>
      )}
      {load.kind === 'ok' && load.orders.length > 0 && (
        <ul className="order-rows">
          {load.orders.map((o) => (
            <li key={o.id}>
              <button type="button" className="order-row" onClick={() => navigate(`/orders/${o.id}`)}>
                <span className="order-id">{`Order #${o.id}`}</span>
                <StatusBadge status={o.status} />
                <span className="muted order-date">{formatDay(o.placed_at ?? o.created_at)}</span>
                <span className="order-total">{formatPrice(o.total_minor)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </main>
    </div>
  )
}
