// Where the API lives (A4): VITE_API_URL, else the local api. The socket URL is derived.
export const API_URL: string = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/+$/, '')

export const WS_URL: string = `${API_URL.replace(/^http/, 'ws')}/ws/assistant`

// Stripe.js publishable key (GH-40 A2); empty or the .env.example placeholder means cards are unavailable.
const pk = (import.meta.env.VITE_STRIPE_PUBLISHABLE_KEY ?? '').trim()
export const STRIPE_PUBLISHABLE_KEY: string = pk === 'change-me' ? '' : pk
