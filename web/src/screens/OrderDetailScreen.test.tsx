import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, test, vi } from 'vitest'
import type { Api, OrderDetail } from '../lib/api.ts'
import { ApiError } from '../lib/http.ts'
import { OrderDetailScreen } from './OrderDetailScreen.tsx'

const flush = () => act(() => new Promise<void>((r) => setTimeout(r, 0)))
afterEach(cleanup)

const order = (over: Partial<OrderDetail> = {}): OrderDetail => ({
  id: 42,
  status: 'PLACED',
  items: [{ variant_id: 1, name: 'Detergent <b>x</b>', quantity: 2, unit_price_minor: 2699 }],
  subtotal_minor: 5398,
  shipping_minor: 1999,
  total_minor: 7397,
  address: { label: null, full_name: 'Ana Pop', phone: '0700 000 000', street: 'Str. Lalelelor 12', city: 'Cluj-Napoca', county: 'Cluj', postal_code: '400123' },
  payment_method: { brand: 'visa', last4: '4242' },
  delivery_estimate: '2-3 working days',
  created_at: '2026-11-30T12:00:00Z',
  placed_at: '2026-11-30T12:01:00Z',
  ...over,
})

const renderWith = (getOrder: Api['getOrder'], navigate = vi.fn()) =>
  render(<OrderDetailScreen api={{ getOrder, listOrders: async () => [] } as unknown as Api} orderId={42} navigate={navigate} />)

describe('order detail', () => {
  test('placed: items, totals, address, card, voice cancel hint, no cancel button', async () => {
    const getOrder = vi.fn(async () => order())
    renderWith(getOrder)
    expect(screen.getByTestId('order-detail-screen')).toBeDefined()
    expect(screen.getByText('Loading order…')).toBeDefined()
    await flush()
    expect(getOrder).toHaveBeenCalledWith(42)
    expect(screen.getByRole('heading', { level: 1, name: 'Order #42' })).toBeDefined()
    expect(screen.getByText('Detergent <b>x</b>')).toBeDefined()
    expect(screen.getByText('2 × 26.99 RON')).toBeDefined()
    expect(screen.getByText('73.97 RON')).toBeDefined()
    expect(screen.getByText('Visa •••• 4242')).toBeDefined()
    expect(screen.getByText('2-3 working days')).toBeDefined()
    expect(screen.getByText('To cancel, ask the assistant')).toBeDefined()
    expect(screen.queryByRole('button', { name: /cancel/i })).toBeNull()
  })

  test('payment failed links to Settings', async () => {
    const navigate = vi.fn()
    renderWith(async () => order({ status: 'PAYMENT_FAILED' }), navigate)
    await flush()
    expect(screen.getByText('The payment didn’t go through')).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Open Settings' }))
    expect(navigate).toHaveBeenCalledWith('/settings')
  })

  test('404 and error', async () => {
    const navigate = vi.fn()
    renderWith(async () => {
      throw new ApiError(404, 'not_found', 'x')
    }, navigate)
    await flush()
    expect(screen.getByText('We couldn’t find this order.')).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Back to orders' }))
    expect(navigate).toHaveBeenCalledWith('/orders')
    cleanup()
    const getOrder = vi.fn().mockRejectedValueOnce(new Error('x')).mockResolvedValueOnce(order())
    renderWith(getOrder)
    await flush()
    expect(screen.getByText('Couldn’t load this order. Check your connection and try again.')).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await flush()
    expect(screen.getByRole('heading', { level: 1, name: 'Order #42' })).toBeDefined()
  })
})
