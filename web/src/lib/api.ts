// Authed REST helpers for the customer screens (GH-40, docs/API.md). Every call sends the
// session's access token; errors are ApiError (http.ts), 204 resolves undefined.
import type { AuthSession } from './auth/session.ts'
import { API_URL } from './config.ts'
import { apiFetch } from './http.ts'
import type { Address, CardRef, CartLine, Proposal } from './ws/protocol.ts'

export type CategorySlug = 'clothing' | 'laundry-and-cleaning' | 'cosmetics-and-personal-care' | 'small-electronics' | 'home'
export type Preferences = { sizes: Partial<Record<CategorySlug, string>>; preferred_brands: string[] }

export type SavedAddress = Address & { id: number; is_default: boolean }
export type AddressInput = {
  label?: string | null
  full_name: string
  phone: string
  street: string
  city: string
  county: string
  postal_code: string
}

export type PaymentMethod = { id: number; brand: string; last4: string; exp_month: number; exp_year: number; is_primary: boolean }
export type Passkey = { id: number; transports: string[]; created_at: string; last_used_at: string | null }

/** PublicKeyCredential*OptionsJSON and *ResponseJSON as the server sends and takes them. */
export type WebAuthnJSON = Record<string, unknown>

export type ScreenConfirmResult = { proposal_id: number; status: 'AWAITING_BIOMETRIC'; expires_at: string }
export type VerifyResult =
  | {
      proposal_id: number
      status: 'PLACING' | 'PAYMENT_FAILED'
      order_id: number
      payment: { status: 'succeeded' } | { status: 'requires_action'; client_secret: string } | { status: 'declined' }
    }
  | { proposal_id: number; status: 'CANCELLED'; order_id: number; refund: { status: string } }

export type OrderStatus =
  | 'PLACING'
  | 'PLACED'
  | 'PAYMENT_FAILED'
  | 'CANCELLING'
  | 'CANCELLED'
  | 'SHIPPED'
  | 'DELIVERED'
  | (string & {})
export type OrderSummary = { id: number; status: OrderStatus; total_minor: number; created_at: string; placed_at: string | null }
export type OrderDetail = {
  id: number
  status: OrderStatus
  items: { variant_id: number; name: string; quantity: number; unit_price_minor: number }[]
  subtotal_minor: number
  shipping_minor: number
  total_minor: number
  address: Address
  payment_method: Omit<CardRef, 'id'> | null
  delivery_estimate: string
  created_at: string
  placed_at: string | null
}

export type Api = {
  getPreferences(): Promise<Preferences>
  putPreferences(body: Preferences): Promise<Preferences>
  listAddresses(): Promise<SavedAddress[]>
  createAddress(body: AddressInput): Promise<SavedAddress>
  updateAddress(id: number, body: Partial<AddressInput>): Promise<SavedAddress>
  setDefaultAddress(id: number): Promise<SavedAddress>
  deleteAddress(id: number): Promise<void>
  listPaymentMethods(): Promise<PaymentMethod[]>
  createSetupIntent(): Promise<{ client_secret: string }>
  savePaymentMethod(setupIntentId: string): Promise<PaymentMethod>
  setPrimaryPaymentMethod(id: number): Promise<PaymentMethod>
  deletePaymentMethod(id: number): Promise<void>
  listPasskeys(): Promise<Passkey[]>
  deletePasskey(id: number): Promise<void>
  passkeyRegisterOptions(): Promise<WebAuthnJSON>
  passkeyRegisterVerify(credential: WebAuthnJSON): Promise<Passkey>
  screenConfirm(proposalId: number): Promise<ScreenConfirmResult>
  proposalWebauthnOptions(proposalId: number): Promise<WebAuthnJSON>
  proposalWebauthnVerify(proposalId: number, assertion: WebAuthnJSON): Promise<VerifyResult>
  listOrders(): Promise<OrderSummary[]>
  getOrder(id: number): Promise<OrderDetail>
  // Optional so test fakes need not implement it (demo: product card photo).
  getProductImages?(productId: number): Promise<{ product_id: number; images: { id: number; alt_text: string | null; position: number }[] }>
}

// Re-exported so screens import their types from one place.
export type { Address, CardRef, CartLine, Proposal }

export function createApi(
  session: Pick<AuthSession, 'getAccessToken'>,
  options: { apiUrl?: string; fetchImpl?: typeof fetch } = {},
): Api {
  const apiUrl = options.apiUrl ?? API_URL
  const fetchImpl = options.fetchImpl ?? ((...args) => fetch(...args))

  async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = { Authorization: `Bearer ${await session.getAccessToken()}` }
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    return apiFetch<T>(
      `${apiUrl}${path}`,
      { method, headers, body: body === undefined ? undefined : JSON.stringify(body) },
      fetchImpl,
    )
  }

  return {
    getPreferences: () => call('GET', '/me/preferences'),
    putPreferences: (body) => call('PUT', '/me/preferences', body),
    listAddresses: () => call('GET', '/me/addresses'),
    createAddress: (body) => call('POST', '/me/addresses', body),
    updateAddress: (id, body) => call('PATCH', `/me/addresses/${id}`, body),
    setDefaultAddress: (id) => call('POST', `/me/addresses/${id}/default`),
    deleteAddress: (id) => call('DELETE', `/me/addresses/${id}`),
    listPaymentMethods: () => call('GET', '/me/payment-methods'),
    createSetupIntent: () => call('POST', '/me/payment-methods/setup-intent'),
    savePaymentMethod: (setupIntentId) => call('POST', '/me/payment-methods', { setup_intent_id: setupIntentId }),
    setPrimaryPaymentMethod: (id) => call('POST', `/me/payment-methods/${id}/primary`),
    deletePaymentMethod: (id) => call('DELETE', `/me/payment-methods/${id}`),
    listPasskeys: () => call('GET', '/me/passkeys'),
    deletePasskey: (id) => call('DELETE', `/me/passkeys/${id}`),
    passkeyRegisterOptions: () => call('POST', '/webauthn/register/options'),
    passkeyRegisterVerify: (credential) => call('POST', '/webauthn/register/verify', credential),
    screenConfirm: (proposalId) => call('POST', `/proposals/${proposalId}/screen-confirm`),
    proposalWebauthnOptions: (proposalId) => call('POST', `/proposals/${proposalId}/webauthn/options`),
    proposalWebauthnVerify: (proposalId, assertion) => call('POST', `/proposals/${proposalId}/webauthn/verify`, assertion),
    listOrders: () => call('GET', '/me/orders'),
    getOrder: (id) => call('GET', `/me/orders/${id}`),
    getProductImages: (productId) => call('GET', `/products/${productId}/images`),
  }
}
