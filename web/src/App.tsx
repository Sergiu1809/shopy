// Routes (A1; GH-40 A3): /login, /signup, /app, /onboarding, /settings, /orders, /orders/:id.
// Signed in + unknown path → /app; without a passkey → /onboarding once per tab.
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { createApi } from './lib/api.ts'
import { createAuthSession, type AuthSession } from './lib/auth/session.ts'
import { LOGOUT_EVENT } from './screens/Header.tsx'
import { WS_URL } from './lib/config.ts'
import { onboardingSkipped, skipOnboarding } from './lib/onboarding.ts'
import { useRoute } from './lib/router.ts'
import { stripeClient } from './lib/stripe.ts'
import { createAssistantClient, type ClientEvent } from './lib/ws/assistantClient.ts'
import { AssistantScreen } from './screens/AssistantScreen.tsx'
import { LoginScreen, SignupScreen } from './screens/AuthScreens.tsx'
import { OnboardingScreen } from './screens/OnboardingScreen.tsx'
import { OrderDetailScreen } from './screens/OrderDetailScreen.tsx'
import { OrdersScreen } from './screens/OrdersScreen.tsx'
import { SettingsScreen } from './screens/SettingsScreen.tsx'

const AUTH_PATHS = new Set(['/login', '/signup'])
const APP_PATHS = new Set(['/app', '/onboarding', '/settings', '/orders'])
const ORDER_PATH = /^\/orders\/([1-9][0-9]{0,17})$/

function isAppPath(path: string): boolean {
  return APP_PATHS.has(path) || ORDER_PATH.test(path)
}

function App({ session: given }: { session?: AuthSession }) {
  const [session] = useState(() => given ?? createAuthSession())
  const [restored, setRestored] = useState(false)
  const [path, navigate] = useRoute()
  const signedIn = useSyncExternalStore(session.subscribe, session.isSignedIn)
  const api = useMemo(() => createApi(session), [session])

  useEffect(() => {
    let live = true
    void session.restore().then(() => live && setRestored(true))
    return () => {
      live = false
    }
  }, [session])

  // Log out from the header menu (GH-60): end the session, then the route guard sends to /login.
  useEffect(() => {
    const out = () => void (session.logout?.() ?? Promise.resolve()).then(() => navigate('/login', true))
    window.addEventListener(LOGOUT_EVENT, out)
    return () => window.removeEventListener(LOGOUT_EVENT, out)
  }, [session, navigate])

  useEffect(() => {
    if (!restored) return
    if (signedIn && !isAppPath(path)) navigate('/app', true)
    else if (!signedIn && !AUTH_PATHS.has(path)) navigate('/login', true)
  }, [restored, signedIn, path, navigate])

  // Once per tab: a customer without a passkey is sent to /onboarding (A3).
  useEffect(() => {
    if (!restored || !signedIn || onboardingSkipped()) return
    let live = true
    api.listPasskeys().then(
      (passkeys) => {
        if (!live || passkeys.length > 0 || onboardingSkipped()) return
        skipOnboarding()
        if (window.location.pathname !== '/onboarding') navigate('/onboarding')
      },
      () => {},
    )
    return () => {
      live = false
    }
  }, [restored, signedIn, api, navigate])

  // After sign up the screen goes to /onboarding instead of /app (A3).
  const afterSignup = useCallback(
    (to: string, replace?: boolean) => navigate(to === '/app' ? '/onboarding' : to, replace),
    [navigate],
  )

  const connect = useCallback(
    (onEvent: (event: ClientEvent) => void) =>
      createAssistantClient({
        url: WS_URL,
        getToken: () => session.getAccessToken(),
        refreshToken: () => session.refresh(),
        onEvent,
        resume: true,
      }),
    [session],
  )

  if (!restored) return null
  if (signedIn && path === '/app') return <AssistantScreen connect={connect} api={api} stripe={stripeClient} navigate={navigate} />
  if (signedIn && path === '/onboarding') return <OnboardingScreen api={api} navigate={navigate} />
  if (signedIn && path === '/settings') return <SettingsScreen api={api} stripe={stripeClient} navigate={navigate} />
  if (signedIn && path === '/orders') return <OrdersScreen api={api} navigate={navigate} />
  const order = signedIn ? ORDER_PATH.exec(path) : null
  if (order) return <OrderDetailScreen key={order[1]} api={api} orderId={Number(order[1])} navigate={navigate} />
  if (!signedIn && path === '/signup') return <SignupScreen session={session} navigate={afterSignup} />
  if (!signedIn && path === '/login') return <LoginScreen session={session} navigate={navigate} />
  return null
}

export default App
