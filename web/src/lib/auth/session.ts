// The signed-in state (A2): the access token lives in memory only; the refresh token is the
// server's httpOnly cookie. Refresh is single-flight; a token with < 60 s left is refreshed.
import { API_URL } from '../config.ts'
import { apiFetch } from '../http.ts'

type TokenOut = { access_token: string; token_type: 'bearer'; expires_in: number }

const REFRESH_MARGIN_MS = 60_000

export type AuthSession = {
  login(email: string, password: string): Promise<void>
  register(email: string, password: string): Promise<void>
  refresh(): Promise<string>
  restore(): Promise<boolean>
  getAccessToken(): Promise<string>
  isSignedIn(): boolean
  subscribe(listener: () => void): () => void
  // Optional so test fakes need not implement it.
  logout?(): Promise<void>
}

export function createAuthSession(
  options: { apiUrl?: string; fetchImpl?: typeof fetch; now?: () => number } = {},
): AuthSession {
  const apiUrl = options.apiUrl ?? API_URL
  const fetchImpl = options.fetchImpl ?? ((...args) => fetch(...args))
  const now = options.now ?? Date.now
  let token: string | null = null
  let expiresAt = 0
  let refreshing: Promise<string> | null = null
  const listeners = new Set<() => void>()

  const notify = () => listeners.forEach((l) => l())

  function store(body: TokenOut): string {
    token = body.access_token
    expiresAt = now() + body.expires_in * 1000
    notify()
    return token
  }

  function post(path: string, body?: unknown): Promise<TokenOut> {
    return apiFetch<TokenOut>(
      `${apiUrl}${path}`,
      {
        method: 'POST',
        credentials: 'include',
        headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
      },
      fetchImpl,
    )
  }

  function refresh(): Promise<string> {
    if (!refreshing) {
      refreshing = post('/auth/refresh')
        .then(store, (error: unknown) => {
          if (token !== null) {
            token = null
            expiresAt = 0
            notify()
          }
          throw error
        })
        .finally(() => {
          refreshing = null
        })
    }
    return refreshing
  }

  return {
    async login(email, password) {
      store(await post('/auth/login', { email, password }))
    },
    async register(email, password) {
      store(await post('/auth/register', { email, password }))
    },
    refresh,
    async restore() {
      try {
        await refresh()
        return true
      } catch {
        return false
      }
    },
    async getAccessToken() {
      if (token !== null && expiresAt - now() > REFRESH_MARGIN_MS) return token
      return refresh()
    },
    isSignedIn: () => token !== null,
    async logout() {
      // The server revokes the refresh cookie (POST /auth/logout, always 204); the app
      // forgets its access token whatever the network says.
      try {
        await fetchImpl(`${apiUrl}/auth/logout`, { method: 'POST', credentials: 'include' })
      } catch {
        // offline: the local session still ends
      }
      token = null
      expiresAt = 0
      notify()
    },
    subscribe(listener) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
  }
}
