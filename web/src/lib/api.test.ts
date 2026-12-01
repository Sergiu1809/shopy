import { describe, expect, test, vi } from 'vitest'
import { createApi } from './api.ts'

function setup(status = 200, body: unknown = {}) {
  const fetchImpl = vi.fn(
    async (..._args: Parameters<typeof fetch>) =>
      new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
  )
  const api = createApi({ getAccessToken: async () => 'tok' }, { apiUrl: 'http://api', fetchImpl })
  const call = (i = 0) => {
    const [url, init] = fetchImpl.mock.calls[i]
    const headers = new Headers(init?.headers)
    return { url, method: init?.method ?? 'GET', auth: headers.get('Authorization'), body: init?.body ? JSON.parse(String(init.body)) : undefined }
  }
  return { api, call }
}

describe('api', () => {
  test.each([
    ['getPreferences', [], 'GET', '/me/preferences'],
    ['putPreferences', [{ sizes: {}, preferred_brands: [] }], 'PUT', '/me/preferences'],
    ['listAddresses', [], 'GET', '/me/addresses'],
    ['createAddress', [{ full_name: 'A', phone: '1', street: 's', city: 'c', county: 'k', postal_code: '400001' }], 'POST', '/me/addresses'],
    ['updateAddress', [3, { label: null }], 'PATCH', '/me/addresses/3'],
    ['setDefaultAddress', [3], 'POST', '/me/addresses/3/default'],
    ['deleteAddress', [3], 'DELETE', '/me/addresses/3'],
    ['listPaymentMethods', [], 'GET', '/me/payment-methods'],
    ['createSetupIntent', [], 'POST', '/me/payment-methods/setup-intent'],
    ['savePaymentMethod', ['seti_1'], 'POST', '/me/payment-methods'],
    ['setPrimaryPaymentMethod', [4], 'POST', '/me/payment-methods/4/primary'],
    ['deletePaymentMethod', [4], 'DELETE', '/me/payment-methods/4'],
    ['listPasskeys', [], 'GET', '/me/passkeys'],
    ['deletePasskey', [2], 'DELETE', '/me/passkeys/2'],
    ['passkeyRegisterOptions', [], 'POST', '/webauthn/register/options'],
    ['passkeyRegisterVerify', [{ id: 'x' }], 'POST', '/webauthn/register/verify'],
    ['screenConfirm', [7], 'POST', '/proposals/7/screen-confirm'],
    ['proposalWebauthnOptions', [7], 'POST', '/proposals/7/webauthn/options'],
    ['proposalWebauthnVerify', [7, { id: 'x' }], 'POST', '/proposals/7/webauthn/verify'],
    ['listOrders', [], 'GET', '/me/orders'],
    ['getOrder', [12], 'GET', '/me/orders/12'],
  ] as const)('%s → %s %s with the bearer token', async (name, args, method, path) => {
    const { api, call } = setup()
    await (api[name] as (...a: unknown[]) => Promise<unknown>)(...args)
    const c = call()
    expect(c.url).toBe(`http://api${path}`)
    expect(c.method).toBe(method)
    expect(c.auth).toBe('Bearer tok')
  })

  test('bodies are sent as JSON', async () => {
    const { api, call } = setup(201)
    await api.savePaymentMethod('seti_1')
    expect(call().body).toEqual({ setup_intent_id: 'seti_1' })
  })

  test('a 204 resolves undefined', async () => {
    const { api } = setup(204)
    await expect(api.deleteAddress(1)).resolves.toBeUndefined()
  })
})
