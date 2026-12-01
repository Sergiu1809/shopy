import { describe, expect, test, vi } from 'vitest'
import { createStripeClient } from './stripe.ts'

function fakeStripe() {
  return {
    confirmSetup: vi.fn(async () => ({ setupIntent: { id: 'seti_1', status: 'succeeded' } })),
    handleNextAction: vi.fn(async () => ({ paymentIntent: { id: 'pi_1', status: 'succeeded' } })),
    elements: vi.fn(),
  }
}

describe('stripe', () => {
  test('unavailable without a usable key', async () => {
    expect(createStripeClient({ publishableKey: '' }).available).toBe(false)
    expect(createStripeClient({ publishableKey: 'change-me' }).available).toBe(false)
    await expect(createStripeClient({ publishableKey: '' }).load()).rejects.toThrow()
  })

  test('loads once, lazily', async () => {
    const stripe = fakeStripe()
    const loader = vi.fn(async () => stripe)
    const client = createStripeClient({ publishableKey: 'pk_test_1', loader })
    expect(loader).not.toHaveBeenCalled()
    await Promise.all([client.load(), client.load()])
    expect(loader).toHaveBeenCalledTimes(1)
    expect(loader).toHaveBeenCalledWith('pk_test_1')
  })

  test('confirmSetup without redirect gives the SetupIntent id', async () => {
    const stripe = fakeStripe()
    const client = createStripeClient({ publishableKey: 'pk_test_1', loader: async () => stripe })
    const elements = {}
    await expect(client.confirmSetup(elements)).resolves.toEqual({ setupIntentId: 'seti_1' })
    expect(stripe.confirmSetup).toHaveBeenCalledWith({ elements, redirect: 'if_required' })
  })

  test('confirmSetup error is returned as a message', async () => {
    const stripe = fakeStripe()
    stripe.confirmSetup.mockResolvedValueOnce({ error: { message: 'Card declined.' } } as never)
    const client = createStripeClient({ publishableKey: 'pk_test_1', loader: async () => stripe })
    await expect(client.confirmSetup({})).resolves.toEqual({ error: 'Card declined.' })
  })

  test('handleNextAction passes the client secret', async () => {
    const stripe = fakeStripe()
    const client = createStripeClient({ publishableKey: 'pk_test_1', loader: async () => stripe })
    await expect(client.handleNextAction('pi_1_secret_x')).resolves.toEqual({ status: 'succeeded' })
    expect(stripe.handleNextAction).toHaveBeenCalledWith({ clientSecret: 'pi_1_secret_x' })
  })
})
