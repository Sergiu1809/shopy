import { describe, expect, test, vi } from 'vitest'
import { createAuthSession } from './session.ts'

type Call = { url: string; init: RequestInit }

function fakeFetch(handler: (url: string) => [number, unknown]) {
  const calls: Call[] = []
  const impl: typeof fetch = async (input, init) => {
    const url = String(input)
    calls.push({ url, init: init ?? {} })
    const [status, body] = handler(url)
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  }
  return { impl, calls }
}

const token = (n: number) => ({ access_token: `tok-${n}`, token_type: 'bearer', expires_in: 900 })
const unauthorized = { error: { code: 'unauthorized', message: 'Invalid or expired refresh token.' } }

describe('auth session', () => {
  test('login posts the credentials with cookies and keeps the token in memory', async () => {
    const { impl, calls } = fakeFetch(() => [200, token(1)])
    const session = createAuthSession({ apiUrl: 'http://api', fetchImpl: impl })
    await session.login('ana@example.com', 'Secret123')
    expect(calls[0].url).toBe('http://api/auth/login')
    expect(calls[0].init.method).toBe('POST')
    expect(calls[0].init.credentials).toBe('include')
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ email: 'ana@example.com', password: 'Secret123' })
    expect(session.isSignedIn()).toBe(true)
    expect(await session.getAccessToken()).toBe('tok-1')
    expect(calls).toHaveLength(1)
    expect(window.localStorage.length).toBe(0)
    expect(window.sessionStorage.length).toBe(0)
  })

  test('register posts to /auth/register', async () => {
    const { impl, calls } = fakeFetch(() => [201, token(1)])
    const session = createAuthSession({ apiUrl: 'http://api', fetchImpl: impl })
    await session.register('ana@example.com', 'Secret123')
    expect(calls[0].url).toBe('http://api/auth/register')
    expect(session.isSignedIn()).toBe(true)
  })

  test('a failed login throws the ApiError and stays signed out', async () => {
    const body = { error: { code: 'invalid_credentials', message: 'Invalid email or password.' } }
    const { impl } = fakeFetch(() => [401, body])
    const session = createAuthSession({ apiUrl: 'http://api', fetchImpl: impl })
    await expect(session.login('a@b.ro', 'x')).rejects.toMatchObject({ status: 401, code: 'invalid_credentials' })
    expect(session.isSignedIn()).toBe(false)
  })

  test('restore signs in with one refresh, or reports signed out', async () => {
    const ok = fakeFetch(() => [200, token(2)])
    const session = createAuthSession({ apiUrl: 'http://api', fetchImpl: ok.impl })
    expect(await session.restore()).toBe(true)
    expect(ok.calls.map((c) => c.url)).toEqual(['http://api/auth/refresh'])
    expect(ok.calls[0].init.credentials).toBe('include')

    const no = fakeFetch(() => [401, unauthorized])
    const other = createAuthSession({ apiUrl: 'http://api', fetchImpl: no.impl })
    expect(await other.restore()).toBe(false)
    expect(other.isSignedIn()).toBe(false)
  })

  test('refresh is single-flight', async () => {
    let n = 0
    const { impl, calls } = fakeFetch(() => [200, token(++n)])
    const session = createAuthSession({ apiUrl: 'http://api', fetchImpl: impl })
    const [a, b, c] = await Promise.all([session.refresh(), session.refresh(), session.refresh()])
    expect(calls).toHaveLength(1)
    expect([a, b, c]).toEqual(['tok-1', 'tok-1', 'tok-1'])
  })

  test('getAccessToken refreshes when less than 60 s are left', async () => {
    let now = 1_000_000
    let n = 0
    const { impl, calls } = fakeFetch(() => [200, token(++n)])
    const session = createAuthSession({ apiUrl: 'http://api', fetchImpl: impl, now: () => now })
    await session.login('a@b.ro', 'Secret123')
    now += 839_000 // 61 s left
    expect(await session.getAccessToken()).toBe('tok-1')
    now += 2_000 // 59 s left
    expect(await session.getAccessToken()).toBe('tok-2')
    expect(calls.map((c) => c.url)).toEqual(['http://api/auth/login', 'http://api/auth/refresh'])
  })

  test('a refresh 401 signs out and notifies subscribers', async () => {
    let fail = false
    const { impl } = fakeFetch(() => (fail ? [401, unauthorized] : [200, token(1)]))
    const session = createAuthSession({ apiUrl: 'http://api', fetchImpl: impl })
    await session.login('a@b.ro', 'Secret123')
    const listener = vi.fn()
    session.subscribe(listener)
    fail = true
    await expect(session.refresh()).rejects.toMatchObject({ status: 401 })
    expect(session.isSignedIn()).toBe(false)
    expect(listener).toHaveBeenCalled()
  })
})
