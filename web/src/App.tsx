// Routes (A1): /login, /signup, /app; / and unknown paths go by the auth state.
import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { createAuthSession, type AuthSession } from './lib/auth/session.ts'
import { WS_URL } from './lib/config.ts'
import { useRoute } from './lib/router.ts'
import { createAssistantClient, type ClientEvent } from './lib/ws/assistantClient.ts'
import { AssistantScreen } from './screens/AssistantScreen.tsx'
import { LoginScreen, SignupScreen } from './screens/AuthScreens.tsx'

const AUTH_PATHS = new Set(['/login', '/signup'])

function App({ session: given }: { session?: AuthSession }) {
  const [session] = useState(() => given ?? createAuthSession())
  const [restored, setRestored] = useState(false)
  const [path, navigate] = useRoute()
  const signedIn = useSyncExternalStore(session.subscribe, session.isSignedIn)

  useEffect(() => {
    let live = true
    void session.restore().then(() => live && setRestored(true))
    return () => {
      live = false
    }
  }, [session])

  useEffect(() => {
    if (!restored) return
    if (signedIn && path !== '/app') navigate('/app', true)
    else if (!signedIn && !AUTH_PATHS.has(path)) navigate('/login', true)
  }, [restored, signedIn, path, navigate])

  const connect = useCallback(
    (onEvent: (event: ClientEvent) => void) =>
      createAssistantClient({
        url: WS_URL,
        getToken: () => session.getAccessToken(),
        refreshToken: () => session.refresh(),
        onEvent,
      }),
    [session],
  )

  if (!restored) return null
  if (signedIn && path === '/app') return <AssistantScreen connect={connect} />
  if (!signedIn && path === '/signup') return <SignupScreen session={session} navigate={navigate} />
  if (!signedIn && path === '/login') return <LoginScreen session={session} navigate={navigate} />
  return null
}

export default App
