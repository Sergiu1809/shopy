import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, test, vi } from 'vitest'
import type { Api, OrderSummary } from '../lib/api.ts'
import { OrdersScreen } from './OrdersScreen.tsx'

const flush = () => act(() => new Promise<void>((r) => setTimeout(r, 0)))
afterEach(cleanup)

const orders: OrderSummary[] = [
  { id: 42, status: 'PLACING', total_minor: 12896, created_at: '2026-11-30T12:00:00Z', placed_at: null },
  { id: 41, status: 'PAYMENT_FAILED', total_minor: 7498, created_at: '2026-11-21T12:00:00Z', placed_at: null },
]

describe('orders screen', () => {
  test('loading, then rows with badges that open the detail; no cancel button', async () => {
    const navigate = vi.fn()
    const api = { listOrders: vi.fn(async () => orders) } as unknown as Api
    render(<OrdersScreen api={api} navigate={navigate} />)
    expect(screen.getByTestId('orders-screen')).toBeDefined()
    expect(screen.getByText('Loading orders…')).toBeDefined()
    await flush()
    expect(screen.getByRole('heading', { level: 1, name: 'Orders' })).toBeDefined()
    expect(screen.getByText('Placing')).toBeDefined()
    expect(screen.getByText('Payment failed')).toBeDefined()
    expect(screen.getByText('128.96 RON')).toBeDefined()
    expect(screen.getByText('30 Nov 2026')).toBeDefined()
    expect(screen.queryByRole('button', { name: /cancel/i })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /Order #42/ }))
    expect(navigate).toHaveBeenCalledWith('/orders/42')
  })

  test('empty', async () => {
    const navigate = vi.fn()
    render(<OrdersScreen api={{ listOrders: async () => [] } as unknown as Api} navigate={navigate} />)
    await flush()
    expect(screen.getByText('No orders yet.')).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Go to the assistant' }))
    expect(navigate).toHaveBeenCalledWith('/app')
  })

  test('error and Try again', async () => {
    const listOrders = vi.fn().mockRejectedValueOnce(new Error('x')).mockResolvedValueOnce(orders)
    render(<OrdersScreen api={{ listOrders } as unknown as Api} navigate={() => {}} />)
    await flush()
    expect(screen.getByText('Couldn’t load your orders. Check your connection and try again.')).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await flush()
    expect(screen.getByText('Placing')).toBeDefined()
  })
})
