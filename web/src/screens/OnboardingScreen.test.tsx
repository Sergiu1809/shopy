import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Api } from '../lib/api.ts'
import { ApiError } from '../lib/http.ts'
import { ONBOARDING_SKIPPED_KEY } from '../lib/onboarding.ts'
import { OnboardingScreen } from './OnboardingScreen.tsx'

function stubWebAuthn(create: () => Promise<unknown>) {
  vi.stubGlobal('PublicKeyCredential', {
    parseCreationOptionsFromJSON: (o: unknown) => o,
    parseRequestOptionsFromJSON: (o: unknown) => o,
  })
  Object.defineProperty(navigator, 'credentials', { configurable: true, value: { create: vi.fn(create), get: vi.fn() } })
}

function fakeApi(over: Partial<Api> = {}): Api {
  return {
    passkeyRegisterOptions: vi.fn(async () => ({ challenge: 'x' })),
    passkeyRegisterVerify: vi.fn(async () => ({ id: 1, transports: [], created_at: '2026-12-01T00:00:00Z', last_used_at: null })),
    ...over,
  } as unknown as Api
}

beforeEach(() => sessionStorage.clear())
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  Object.defineProperty(navigator, 'credentials', { configurable: true, value: undefined })
  window.history.replaceState(null, '', '/')
})

test('default state: heading, create passkey and not now', () => {
  stubWebAuthn(async () => null)
  render(<OnboardingScreen api={fakeApi()} navigate={vi.fn()} />)
  expect(screen.getByTestId('onboarding-screen')).toBeDefined()
  expect(screen.getByRole('heading', { level: 1, name: 'Set up Face ID' })).toBeDefined()
  expect(screen.getByRole('button', { name: 'Create passkey' })).toBeDefined()
  expect(screen.getByRole('button', { name: 'Not now' })).toBeDefined()
})

test('create passkey registers, verifies and shows success', async () => {
  stubWebAuthn(async () => ({ id: 'c', toJSON: () => ({ id: 'c' }) }))
  const api = fakeApi()
  const navigate = vi.fn()
  render(<OnboardingScreen api={api} navigate={navigate} />)
  fireEvent.click(screen.getByRole('button', { name: 'Create passkey' }))
  expect(await screen.findByText('Face ID is ready')).toBeDefined()
  expect(api.passkeyRegisterVerify).toHaveBeenCalledWith({ id: 'c' })
  fireEvent.click(screen.getByRole('button', { name: 'Start shopping' }))
  expect(navigate).toHaveBeenCalledWith('/app')
})

test('a cancelled prompt shows the try again state', async () => {
  stubWebAuthn(async () => {
    throw new DOMException('no', 'NotAllowedError')
  })
  render(<OnboardingScreen api={fakeApi()} navigate={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Create passkey' }))
  expect(await screen.findByText('Face ID wasn’t set up')).toBeDefined()
  expect(screen.getByRole('button', { name: 'Try again' })).toBeDefined()
})

test('a server error shows the generic error', async () => {
  stubWebAuthn(async () => null)
  const api = fakeApi({
    passkeyRegisterOptions: vi.fn(async () => {
      throw new ApiError(0, 'network', 'Network error.')
    }),
  })
  render(<OnboardingScreen api={api} navigate={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Create passkey' }))
  expect(await screen.findByText('Something went wrong. Check your connection and try again.')).toBeDefined()
})

test('an unsupported browser shows the warning and continue', () => {
  vi.stubGlobal('PublicKeyCredential', undefined)
  const navigate = vi.fn()
  render(<OnboardingScreen api={fakeApi()} navigate={navigate} />)
  expect(screen.getByText('This browser can’t create a passkey')).toBeDefined()
  expect(screen.queryByRole('button', { name: 'Create passkey' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Continue without ordering' }))
  expect(navigate).toHaveBeenCalledWith('/app')
})

test('not now sets the skip flag and goes to /app', () => {
  stubWebAuthn(async () => null)
  const navigate = vi.fn()
  render(<OnboardingScreen api={fakeApi()} navigate={navigate} />)
  fireEvent.click(screen.getByRole('button', { name: 'Not now' }))
  expect(sessionStorage.getItem(ONBOARDING_SKIPPED_KEY)).not.toBeNull()
  expect(navigate).toHaveBeenCalledWith('/app')
})

test('from checkout shows the blocked state with back to the cart', () => {
  stubWebAuthn(async () => null)
  window.history.replaceState(null, '', '/onboarding?from=checkout')
  const navigate = vi.fn()
  render(<OnboardingScreen api={fakeApi()} navigate={navigate} />)
  expect(screen.getByText('Set up Face ID to place this order')).toBeDefined()
  fireEvent.click(screen.getByRole('button', { name: 'Back to the cart' }))
  expect(navigate).toHaveBeenCalledWith('/app')
})
