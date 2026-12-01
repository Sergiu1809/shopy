import { describe, expect, test } from 'vitest'
import { parseServerEvent } from './protocol.ts'

describe('protocol', () => {
  test.each([
    'ui.cart_updated',
    'proposal.created',
    'proposal.ambiguous',
    'proposal.screen_fallback',
    'confirmation.required',
    'proposal.invalidated',
    'proposal.expired',
    'order.placed',
    'order.payment_failed',
    'order.cancelled',
  ])('%s is known', (type) => {
    expect(parseServerEvent(JSON.stringify({ v: 1, type }))).toEqual({ v: 1, type })
  })

  test('an unknown type is ignored', () => {
    expect(parseServerEvent(JSON.stringify({ v: 1, type: 'audio.chunk' }))).toBeNull()
  })
})
