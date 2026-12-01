import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, test, vi } from 'vitest'
import type { Cart } from '../lib/ws/protocol.ts'
import { CartDrawer } from './CartDrawer.tsx'

afterEach(cleanup)

const line = (over: Partial<Cart['lines'][number]> = {}) => ({
  variant_id: 1,
  product_id: 1,
  name: 'Detergent lichid Color, 2,2 l',
  brand: 'Ariel',
  attributes: {},
  quantity: 1,
  unit_price_minor: 5499,
  line_total_minor: 5499,
  ...over,
})

describe('cart drawer (A6, read-only)', () => {
  test('empty cart', () => {
    const onClose = vi.fn()
    render(<CartDrawer cart={null} onClose={onClose} />)
    expect(screen.getByRole('dialog', { name: 'Cart' })).toBeDefined()
    expect(screen.getByText('Your cart is empty.')).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Back to the assistant' }))
    expect(onClose).toHaveBeenCalled()
  })

  test('lines and server totals, no quantity controls, Remove or Undo', () => {
    const cart: Cart = {
      lines: [
        line(),
        line({ variant_id: 2, brand: 'Lenor', name: 'Balsam', quantity: 2, unit_price_minor: 2699, line_total_minor: 5398 }),
      ],
      subtotal_minor: 10897,
      shipping_minor: 1999,
      total_minor: 12896,
    }
    render(<CartDrawer cart={cart} onClose={() => {}} />)
    expect(screen.getByRole('dialog', { name: 'Cart · 3 items' })).toBeDefined()
    expect(screen.getByText('Ariel · Detergent lichid Color, 2,2 l')).toBeDefined()
    expect(screen.getByText('2 × 26.99 RON')).toBeDefined()
    expect(screen.getByText('53.98 RON')).toBeDefined()
    expect(screen.getByText('108.97 RON')).toBeDefined()
    expect(screen.getByText('19.99 RON')).toBeDefined()
    expect(screen.getByText('128.96 RON')).toBeDefined()
    expect(screen.getByText('Ask the assistant to place the order.')).toBeDefined()
    expect(screen.queryByRole('button', { name: /remove|undo|increase|decrease|[−+]/i })).toBeNull()
  })

  test('free shipping and the missing passkey notice', () => {
    const navigate = vi.fn()
    const cart: Cart = { lines: [line({ line_total_minor: 22386 })], subtotal_minor: 22386, shipping_minor: 0, total_minor: 22386 }
    render(<CartDrawer cart={cart} onClose={() => {}} hasPasskey={false} navigate={navigate} />)
    expect(screen.getByText('Free')).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Set up Face ID' }))
    expect(navigate).toHaveBeenCalledWith('/onboarding')
  })

  test('Escape closes', () => {
    const onClose = vi.fn()
    render(<CartDrawer cart={null} onClose={onClose} />)
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
    expect(onClose).toHaveBeenCalled()
  })
})
