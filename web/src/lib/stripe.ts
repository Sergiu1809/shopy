// Stripe.js, loaded lazily once (GH-40 A1). Injectable: tests pass a fake loader.
import { loadStripe } from '@stripe/stripe-js'
import { STRIPE_PUBLISHABLE_KEY } from './config.ts'

/** The part of Stripe.js the screens use (Payment Element, confirmSetup, handleNextAction). */
export type StripeLike = {
  elements(options: { clientSecret: string; appearance?: unknown }): unknown
  confirmSetup(options: { elements: unknown; redirect: 'if_required' }): Promise<{
    setupIntent?: { id: string; status: string }
    error?: { message?: string }
  }>
  handleNextAction(options: { clientSecret: string }): Promise<{
    paymentIntent?: { id: string; status: string }
    error?: { message?: string }
  }>
}

export type StripeClient = {
  /** false without a usable publishable key: Settings shows "unavailable". */
  available: boolean
  load(): Promise<StripeLike>
  /** After the Payment Element is filled: the SetupIntent id to POST, or Stripe's message. */
  confirmSetup(elements: unknown): Promise<{ setupIntentId: string } | { error: string }>
  /** 3-D Secure for a PaymentIntent that requires_action. */
  handleNextAction(clientSecret: string): Promise<{ status: string } | { error: string }>
}

const GENERIC = 'Something went wrong with the card. Try again.'

export function createStripeClient(
  options: { publishableKey?: string; loader?: (key: string) => Promise<StripeLike | null> } = {},
): StripeClient {
  const raw = (options.publishableKey ?? STRIPE_PUBLISHABLE_KEY).trim()
  const key = raw === 'change-me' ? '' : raw
  const loader = options.loader ?? ((k: string) => loadStripe(k) as unknown as Promise<StripeLike | null>)
  let loading: Promise<StripeLike> | null = null

  function load(): Promise<StripeLike> {
    if (!key) return Promise.reject(new Error('Stripe is not configured.'))
    if (!loading) {
      loading = loader(key).then((s) => {
        if (s === null) {
          loading = null
          throw new Error('Stripe.js failed to load.')
        }
        return s
      })
      loading.catch(() => {
        loading = null
      })
    }
    return loading
  }

  return {
    available: key !== '',
    load,
    async confirmSetup(elements) {
      const stripe = await load()
      const result = await stripe.confirmSetup({ elements, redirect: 'if_required' })
      if (result.error || !result.setupIntent) return { error: result.error?.message ?? GENERIC }
      return { setupIntentId: result.setupIntent.id }
    },
    async handleNextAction(clientSecret) {
      const stripe = await load()
      const result = await stripe.handleNextAction({ clientSecret })
      if (result.error || !result.paymentIntent) return { error: result.error?.message ?? GENERIC }
      return { status: result.paymentIntent.status }
    },
  }
}

/** The app's one client (lazy: nothing loads until a screen calls it). */
export const stripeClient: StripeClient = createStripeClient()
