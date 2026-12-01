import { afterEach, describe, expect, test, vi } from 'vitest'
import { assert, isSupported, register, WebAuthnCancelled, WebAuthnUnsupported } from './index.ts'

const json = { id: 'cred', rawId: 'cred', type: 'public-key', response: {} }

function stubSupported(create: () => Promise<unknown>, get: () => Promise<unknown>) {
  vi.stubGlobal('PublicKeyCredential', {
    parseCreationOptionsFromJSON: vi.fn((o: unknown) => ({ parsed: o })),
    parseRequestOptionsFromJSON: vi.fn((o: unknown) => ({ parsed: o })),
  })
  Object.defineProperty(navigator, 'credentials', { configurable: true, value: { create: vi.fn(create), get: vi.fn(get) } })
}

afterEach(() => {
  vi.unstubAllGlobals()
  Object.defineProperty(navigator, 'credentials', { configurable: true, value: undefined })
})

describe('webauthn', () => {
  test('unsupported without PublicKeyCredential JSON parsing', async () => {
    expect(isSupported()).toBe(false)
    await expect(register({})).rejects.toBeInstanceOf(WebAuthnUnsupported)
  })

  test('register parses options and returns toJSON()', async () => {
    stubSupported(async () => ({ toJSON: () => json }), async () => null)
    expect(isSupported()).toBe(true)
    await expect(register({ challenge: 'c' })).resolves.toEqual(json)
    expect(navigator.credentials.create).toHaveBeenCalledWith({ publicKey: { parsed: { challenge: 'c' } } })
  })

  test('assert parses options and returns toJSON()', async () => {
    stubSupported(async () => null, async () => ({ toJSON: () => json }))
    await expect(assert({ challenge: 'c' })).resolves.toEqual(json)
    expect(navigator.credentials.get).toHaveBeenCalledWith({ publicKey: { parsed: { challenge: 'c' } } })
  })

  test('NotAllowedError is a cancel', async () => {
    stubSupported(async () => null, async () => {
      throw new DOMException('no', 'NotAllowedError')
    })
    await expect(assert({})).rejects.toBeInstanceOf(WebAuthnCancelled)
  })

  test('other errors pass through', async () => {
    const boom = new DOMException('x', 'InvalidStateError')
    stubSupported(async () => {
      throw boom
    }, async () => null)
    await expect(register({})).rejects.toBe(boom)
  })
})
