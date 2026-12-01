// Passkey onboarding (GH-40, DS-shopy-onboarding-passkey): default, registering, success,
// cancelled, not supported, server error, and blocked at checkout (/onboarding?from=checkout).
import { useState } from 'react'
import type { Api } from '../lib/api.ts'
import { skipOnboarding } from '../lib/onboarding.ts'
import { WebAuthnCancelled, isSupported, register } from '../lib/webauthn/index.ts'
import './OnboardingScreen.css'

export type OnboardingScreenProps = { api: Api; navigate: (path: string, replace?: boolean) => void }

type Phase = 'idle' | 'registering' | 'success' | 'cancelled' | 'error'

function FaceIcon() {
  return (
    <span className="big-icon" aria-hidden="true">
      <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d="M2 7V4a2 2 0 0 1 2-2h3M17 2h3a2 2 0 0 1 2 2v3M22 17v3a2 2 0 0 1-2 2h-3M7 22H4a2 2 0 0 1-2-2v-3" />
        <path d="M8 9v1.5M16 9v1.5M12 9v4h-1M9 16c1.7 1.3 4.3 1.3 6 0" />
      </svg>
    </span>
  )
}

const ALERT_ICON = (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="8" cy="8" r="6.5" />
    <path d="M8 4.5v4M8 11v.5" />
  </svg>
)

function Points() {
  return (
    <>
      <p className="lead">Every order is confirmed with Face ID, so nobody can order with just your voice.</p>
      <ul className="points">
        <li>Your face never leaves your iPhone; Shopy stores only the passkey’s public key.</li>
        <li>If Face ID isn’t set up, your iPhone passcode works too.</li>
      </ul>
    </>
  )
}

export function OnboardingScreen({ api, navigate }: OnboardingScreenProps) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [supported] = useState(isSupported)
  const [fromCheckout] = useState(() => new URLSearchParams(window.location.search).get('from') === 'checkout')
  const busy = phase === 'registering'

  async function create() {
    if (busy) return
    setPhase('registering')
    try {
      const options = await api.passkeyRegisterOptions()
      const credential = await register(options)
      await api.passkeyRegisterVerify(credential)
      setPhase('success')
    } catch (error) {
      setPhase(error instanceof WebAuthnCancelled ? 'cancelled' : 'error')
    }
  }

  function notNow() {
    skipOnboarding()
    navigate('/app')
  }

  let body
  if (!supported) {
    body = (
      <>
        <div className="alert warning" role="alert">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M8 1.8 15 14H1z" />
            <path d="M8 6v3.5M8 11.5v.3" />
          </svg>
          <div>
            <p>
              <strong>This browser can’t create a passkey</strong>
              Open Shopy in Safari on an iPhone with Face ID or a passcode, or in a current browser on a computer that
              supports passkeys.
            </p>
          </div>
        </div>
        <div className="actions">
          <button type="button" className="secondary-btn" onClick={notNow}>
            Continue without ordering
          </button>
        </div>
      </>
    )
  } else if (phase === 'success') {
    body = (
      <>
        <div className="alert success" role="status">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <circle cx="8" cy="8" r="6.5" />
            <path d="m5 8.2 2 2 4-4.2" />
          </svg>
          <div>
            <p>
              <strong>Face ID is ready</strong>You can now confirm orders with Face ID.
            </p>
          </div>
        </div>
        <div className="actions">
          <button type="button" className="primary-btn" onClick={() => navigate('/app')}>
            Start shopping
          </button>
        </div>
      </>
    )
  } else {
    const failed = phase === 'cancelled' || phase === 'error'
    body = (
      <>
        {phase === 'cancelled' && (
          <div className="alert" role="alert">
            {ALERT_ICON}
            <div>
              <p>
                <strong>Face ID wasn’t set up</strong>It was cancelled or took too long. Try again when you’re ready.
              </p>
            </div>
          </div>
        )}
        {phase === 'error' && (
          <div className="alert" role="alert">
            {ALERT_ICON}
            <div>
              <p>Something went wrong. Check your connection and try again.</p>
            </div>
          </div>
        )}
        {fromCheckout && !failed && (
          <div className="alert info" role="status">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <circle cx="8" cy="8" r="6.5" />
              <path d="M8 7.5v4M8 4.8v.3" />
            </svg>
            <div>
              <p>
                <strong>Set up Face ID to place this order</strong>Your cart is saved. After this step, ask the assistant
                to place the order again.
              </p>
            </div>
          </div>
        )}
        {!failed && <Points />}
        <div className="actions">
          <button
            type="button"
            className="primary-btn"
            aria-disabled={busy || undefined}
            aria-busy={busy || undefined}
            onClick={create}
          >
            {busy ? (
              <>
                <span className="spinner" aria-hidden="true" />
                Waiting for Face ID…
              </>
            ) : failed ? (
              'Try again'
            ) : (
              'Create passkey'
            )}
          </button>
          {fromCheckout ? (
            <button type="button" className="link-btn" disabled={busy} onClick={() => navigate('/app')}>
              Back to the cart
            </button>
          ) : (
            <button type="button" className="link-btn" disabled={busy} onClick={notNow}>
              Not now
            </button>
          )}
        </div>
      </>
    )
  }

  return (
    <main data-testid="onboarding-screen" className="auth onboarding">
      <div className="auth-card onb">
        <p className="wordmark">Shopy</p>
        <FaceIcon />
        <h1>Set up Face ID</h1>
        {body}
      </div>
    </main>
  )
}
