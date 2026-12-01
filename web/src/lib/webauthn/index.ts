// Native WebAuthn with the JSON helpers (GH-40 A1): no library. A browser without
// PublicKeyCredential.parse*OptionsFromJSON is "not supported" (DS-shopy-onboarding-passkey).
import type { WebAuthnJSON } from '../api.ts'

export class WebAuthnUnsupported extends Error {
  constructor() {
    super('Passkeys are not supported in this browser.')
    this.name = 'WebAuthnUnsupported'
  }
}

/** The person closed or refused the Face ID / passkey prompt (NotAllowedError). */
export class WebAuthnCancelled extends Error {
  constructor() {
    super('The passkey prompt was cancelled.')
    this.name = 'WebAuthnCancelled'
  }
}

type PKC = {
  parseCreationOptionsFromJSON?: (o: unknown) => CredentialCreationOptions['publicKey']
  parseRequestOptionsFromJSON?: (o: unknown) => CredentialRequestOptions['publicKey']
}

function pkc(): PKC | null {
  const value = (globalThis as { PublicKeyCredential?: PKC }).PublicKeyCredential
  return value ?? null
}

export function isSupported(): boolean {
  const p = pkc()
  return (
    p !== null &&
    typeof p.parseCreationOptionsFromJSON === 'function' &&
    typeof p.parseRequestOptionsFromJSON === 'function' &&
    typeof navigator !== 'undefined' &&
    !!navigator.credentials
  )
}

type JSONable = { toJSON(): WebAuthnJSON }

async function run(start: () => Promise<Credential | null>): Promise<WebAuthnJSON> {
  let credential: Credential | null
  try {
    credential = await start()
  } catch (error) {
    if (error instanceof DOMException && error.name === 'NotAllowedError') throw new WebAuthnCancelled()
    throw error
  }
  if (credential === null) throw new WebAuthnCancelled()
  return (credential as unknown as JSONable).toJSON()
}

/** navigator.credentials.create() with the server's creation options; the RegistrationResponseJSON. */
export function register(options: WebAuthnJSON): Promise<WebAuthnJSON> {
  if (!isSupported()) return Promise.reject(new WebAuthnUnsupported())
  const publicKey = pkc()!.parseCreationOptionsFromJSON!(options)
  return run(() => navigator.credentials.create({ publicKey }))
}

/** navigator.credentials.get() with the server's request options; the AuthenticationResponseJSON. */
export function assert(options: WebAuthnJSON): Promise<WebAuthnJSON> {
  if (!isSupported()) return Promise.reject(new WebAuthnUnsupported())
  const publicKey = pkc()!.parseRequestOptionsFromJSON!(options)
  return run(() => navigator.credentials.get({ publicKey }))
}
