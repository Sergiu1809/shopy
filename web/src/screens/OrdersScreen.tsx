// The orders list (DS-shopy-orders, GH-59): newest first from GET /me/orders, one card per order
// (number and date left, total right, a tinted status pill); a tap opens the order in a sheet
// (/orders/:id). No cancel button: cancellation is by voice (D-017).
import { useCallback, useEffect, useState } from 'react'
import type { Api, OrderStatus, OrderSummary } from '../lib/api.ts'
import { formatPrice } from '../lib/format.ts'
import { Card, Pill, Tag } from '../components/ui.tsx'
import { BagIcon } from '../components/icons.tsx'
import { Sheet } from '../components/Sheet.tsx'
import { Header } from './Header.tsx'
import { OrderDetail } from './OrderDetailScreen.tsx'
import './OrdersScreen.css'

export type OrdersScreenProps = {
  api: Api
  navigate: (path: string, replace?: boolean) => void
  /** /orders/:id: the list with that order's sheet open. */
  openId?: number
}

const LABELS: Record<string, [string, 'neutral' | 'success' | 'danger' | 'accent']> = {
  PLACING: ['Placing', 'neutral'],
  PLACED: ['Placed', 'success'],
  PAYMENT_FAILED: ['Payment failed', 'danger'],
  CANCELLING: ['Cancelling', 'neutral'],
  CANCELLED: ['Cancelled', 'danger'],
  SHIPPED: ['Shipped', 'accent'],
  DELIVERED: ['Delivered', 'success'],
}

export function StatusBadge({ status }: { status: OrderStatus }) {
  const [label, tone] = LABELS[status] ?? [status, 'neutral']
  return <Tag tone={tone}>{label}</Tag>
}

const day = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
export function formatDay(iso: string): string {
  return day.format(new Date(iso))
}

type Load = { kind: 'loading' } | { kind: 'error' } | { kind: 'ok'; orders: OrderSummary[] }

export function OrdersScreen({ api, navigate, openId }: OrdersScreenProps) {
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
      <main data-testid="orders-screen" className="orders inner">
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
          <div className="empty-state">
            <span className="empty-icon" aria-hidden="true">
              <BagIcon />
            </span>
            <p className="empty-title">No orders yet.</p>
            <p className="muted">Your orders appear here after you confirm one with Face ID.</p>
            <Pill variant="primary" onClick={() => navigate('/app')}>
              Go to the assistant
            </Pill>
          </div>
        )}
        {load.kind === 'ok' && load.orders.length > 0 && (
          <ul className="order-cards">
            {load.orders.map((o) => (
              <li key={o.id}>
                <Card className="order-card" onClick={() => navigate(`/orders/${o.id}`)}>
                  <span className="order-id">{`Order #${o.id}`}</span>
                  <span className="order-total">{formatPrice(o.total_minor)}</span>
                  <span className="muted order-date">{formatDay(o.placed_at ?? o.created_at)}</span>
                  <StatusBadge status={o.status} />
                </Card>
              </li>
            ))}
          </ul>
        )}
      </main>
      {openId !== undefined && (
        <Sheet title={`Order #${openId}`} level={1} onClose={() => navigate('/orders')} testId="order-detail-screen">
          <OrderDetail api={api} orderId={openId} navigate={navigate} />
        </Sheet>
      )}
    </div>
  )
}
