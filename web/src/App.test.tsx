import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import App from './App.tsx'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('renders the log-in screen when there is no session', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async () =>
        new Response(JSON.stringify({ error: { code: 'unauthorized', message: 'Invalid or expired refresh token.' } }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        }),
    ),
  )
  render(<App />)
  expect(await screen.findByRole('heading', { level: 1, name: 'Log in' })).toBeDefined()
  expect(screen.getByText('Shopy')).toBeDefined()
})
