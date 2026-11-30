// Log in and Sign up (DS-shopy-auth-login, DS-shopy-auth-signup, GH-22).
import { useId, useRef, useState, type FormEvent, type MouseEvent } from 'react'
import { ApiError } from '../lib/http.ts'

type AuthActions = {
  login(email: string, password: string): Promise<void>
  register(email: string, password: string): Promise<void>
}
type Props = { session: AuthActions; navigate: (path: string) => void }

const NETWORK_TEXT = 'Something went wrong. Check your connection and try again.'
const PASSWORD_HINT = '8–128 characters, at least one uppercase letter and one digit.'

type Failure = { alert: string | null; emailTaken: boolean; fields: Partial<Record<'email' | 'password', string>> }
const NO_FAILURE: Failure = { alert: null, emailTaken: false, fields: {} }

function failureFrom(error: unknown): Failure {
  if (!(error instanceof ApiError) || error.status === 0 || error.status >= 500) {
    return { ...NO_FAILURE, alert: NETWORK_TEXT }
  }
  if (error.status === 422) {
    const fields: Failure['fields'] = {}
    for (const f of error.fields) {
      if ((f.field === 'email' || f.field === 'password') && !fields[f.field]) fields[f.field] = f.message
    }
    if (fields.email || fields.password) return { ...NO_FAILURE, fields }
  }
  return { ...NO_FAILURE, alert: error.message, emailTaken: error.code === 'email_taken' }
}

function AlertIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <circle cx="8" cy="8" r="6.5" />
      <path d="M8 4.5v4M8 11v.5" strokeLinecap="round" />
    </svg>
  )
}

function Link({ to, navigate, children }: { to: string; navigate: (p: string) => void; children: string }) {
  const onClick = (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
    e.preventDefault()
    navigate(to)
  }
  return (
    <a href={to} onClick={onClick}>
      {children}
    </a>
  )
}

function AuthForm({ mode, session, navigate }: Props & { mode: 'login' | 'signup' }) {
  const id = useId()
  const emailRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<Failure>(NO_FAILURE)
  const login = mode === 'login'

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setFailure(NO_FAILURE)
    try {
      await (login ? session.login(email, password) : session.register(email, password))
      navigate('/app')
      return
    } catch (error) {
      const next = failureFrom(error)
      setFailure(next)
      setBusy(false)
      // Focus after the inputs are enabled again.
      setTimeout(() => {
        if (next.fields.email) emailRef.current?.focus()
        else if (next.fields.password) passwordRef.current?.focus()
        else if (login && error instanceof ApiError && error.status === 401) {
          setPassword('')
          passwordRef.current?.focus()
        }
      }, 0)
    }
  }

  const emailErr = `${id}-email-err`
  const passwordErr = `${id}-password-err`
  const passwordHint = `${id}-password-hint`
  const passwordDescribedBy =
    [login ? null : passwordHint, failure.fields.password ? passwordErr : null].filter(Boolean).join(' ') || undefined

  return (
    <main className="auth">
      <section className="auth-card">
        <p className="wordmark">Shopy</p>
        <h1>{login ? 'Log in' : 'Create your account'}</h1>
        <form noValidate onSubmit={onSubmit}>
          {failure.alert && (
            <div className="alert" role="alert">
              <AlertIcon />
              <p>
                {failure.alert}
                {failure.emailTaken && (
                  <>
                    {' '}
                    <Link to="/login" navigate={navigate}>
                      Log in instead
                    </Link>
                  </>
                )}
              </p>
            </div>
          )}
          <div className="field">
            <label htmlFor={`${id}-email`}>Email</label>
            <input
              ref={emailRef}
              id={`${id}-email`}
              name="email"
              type="email"
              autoComplete={login ? 'username' : 'email'}
              required
              inputMode="email"
              autoCapitalize="none"
              spellCheck={false}
              value={email}
              disabled={busy}
              onChange={(e) => setEmail(e.target.value)}
              aria-invalid={failure.fields.email ? true : undefined}
              aria-describedby={failure.fields.email ? emailErr : undefined}
            />
            {failure.fields.email && (
              <p className="field-error" id={emailErr}>
                <AlertIcon />
                <span>{failure.fields.email}</span>
              </p>
            )}
          </div>
          <div className="field">
            <label htmlFor={`${id}-password`}>Password</label>
            <input
              ref={passwordRef}
              id={`${id}-password`}
              name="password"
              type="password"
              autoComplete={login ? 'current-password' : 'new-password'}
              required
              value={password}
              disabled={busy}
              onChange={(e) => setPassword(e.target.value)}
              aria-invalid={failure.fields.password ? true : undefined}
              aria-describedby={passwordDescribedBy}
            />
            {!login && (
              <p className="hint" id={passwordHint}>
                {PASSWORD_HINT}
              </p>
            )}
            {failure.fields.password && (
              <p className="field-error" id={passwordErr}>
                <AlertIcon />
                <span>{failure.fields.password}</span>
              </p>
            )}
          </div>
          <button type="submit" className="primary-btn" aria-disabled={busy || undefined} aria-busy={busy || undefined}>
            {busy && <span className="spinner" aria-hidden="true" />}
            {busy ? (login ? 'Logging in…' : 'Creating account…') : login ? 'Log in' : 'Create account'}
          </button>
        </form>
        <p className="switch">
          {login ? 'New here? ' : 'Already have an account? '}
          <Link to={login ? '/signup' : '/login'} navigate={navigate}>
            {login ? 'Create an account' : 'Log in'}
          </Link>
        </p>
      </section>
    </main>
  )
}

export function LoginScreen(props: Props) {
  return <AuthForm mode="login" {...props} />
}

export function SignupScreen(props: Props) {
  return <AuthForm mode="signup" {...props} />
}
