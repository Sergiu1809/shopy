import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from '../App.tsx'
import type { AuthSession } from '../lib/auth/session.ts'
import { FakeWebSocket } from '../test/fakeWebSocket.ts'

function signedInSession(): AuthSession {
  return {
    login: vi.fn(),
    register: vi.fn(),
    refresh: vi.fn(async () => 'tok'),
    restore: vi.fn(async () => true),
    getAccessToken: vi.fn(async () => 'tok'),
    isSignedIn: () => true,
    subscribe: () => () => {},
  }
}

function stubPasskeys(list: unknown[]) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify(list), { status: 200, headers: { 'Content-Type': 'application/json' } })),
  )
}

beforeEach(() => {
  vi.stubGlobal('WebSocket', FakeWebSocket)
  sessionStorage.clear()
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
})

test.each([
  ['/onboarding', 'onboarding-screen'],
  ['/settings', 'settings-screen'],
  ['/orders', 'orders-screen'],
  ['/orders/12', 'order-detail-screen'],
])('signed in, %s renders its screen', async (path, testId) => {
  stubPasskeys([{ id: 1 }])
  window.history.replaceState(null, '', path)
  render(<App session={signedInSession()} />)
  expect(await screen.findByTestId(testId)).toBeDefined()
  expect(window.location.pathname).toBe(path)
})

test('signed in, an unknown path goes to /app', async () => {
  stubPasskeys([{ id: 1 }])
  window.history.replaceState(null, '', '/nope')
  render(<App session={signedInSession()} />)
  await waitFor(() => expect(window.location.pathname).toBe('/app'))
})

test('signed in without a passkey goes to /onboarding once per tab', async () => {
  stubPasskeys([])
  window.history.replaceState(null, '', '/app')
  render(<App session={signedInSession()} />)
  await waitFor(() => expect(window.location.pathname).toBe('/onboarding'))
})

test('without a passkey but "Not now" set, stays on /app', async () => {
  stubPasskeys([])
  sessionStorage.setItem('shopy.onboarding.skipped', '1')
  window.history.replaceState(null, '', '/app')
  render(<App session={signedInSession()} />)
  await new Promise((r) => setTimeout(r, 20))
  expect(window.location.pathname).toBe('/app')
})
