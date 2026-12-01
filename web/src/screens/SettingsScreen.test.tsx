import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { Api, PaymentMethod, Passkey, SavedAddress } from '../lib/api.ts'
import { ApiError } from '../lib/http.ts'
import { createStripeClient, type StripeClient } from '../lib/stripe.ts'
import { SettingsScreen } from './SettingsScreen.tsx'

const home: SavedAddress = {
  id: 1,
  label: 'Home',
  full_name: 'Ana Pop',
  phone: '0700000000',
  street: 'Str. Lalelelor 12',
  city: 'Cluj-Napoca',
  county: 'Cluj',
  postal_code: '400123',
  is_default: true,
} as SavedAddress
const office: SavedAddress = { ...home, id: 2, label: 'Office', is_default: false }
const visa: PaymentMethod = { id: 5, brand: 'visa', last4: '4242', exp_month: 12, exp_year: 2028, is_primary: true }
const mc: PaymentMethod = { id: 6, brand: 'mastercard', last4: '4444', exp_month: 3, exp_year: 2027, is_primary: false }
const key: Passkey = { id: 9, transports: ['internal'], created_at: '2026-11-30T10:00:00Z', last_used_at: null }

function fakeApi(over: Partial<Api> = {}): Api {
  return {
    listAddresses: vi.fn(async () => [home, office]),
    listPaymentMethods: vi.fn(async () => [visa, mc]),
    getPreferences: vi.fn(async () => ({ sizes: { clothing: 'M' }, preferred_brands: ['Ariel'] })),
    listPasskeys: vi.fn(async () => [key]),
    createAddress: vi.fn(async (b) => ({ ...b, id: 3, is_default: false })),
    updateAddress: vi.fn(async (id, b) => ({ ...(id === 2 ? office : home), ...b, id })),
    setDefaultAddress: vi.fn(async (id) => ({ ...office, id, is_default: true })),
    deleteAddress: vi.fn(async () => undefined),
    setPrimaryPaymentMethod: vi.fn(async (id) => ({ ...mc, id, is_primary: true })),
    deletePaymentMethod: vi.fn(async () => undefined),
    createSetupIntent: vi.fn(async () => ({ client_secret: 'seti_secret' })),
    savePaymentMethod: vi.fn(async () => ({ ...mc, id: 7, last4: '1111' })),
    putPreferences: vi.fn(async (b) => b),
    deletePasskey: vi.fn(async () => undefined),
    passkeyRegisterOptions: vi.fn(async () => ({})),
    passkeyRegisterVerify: vi.fn(async () => ({ ...key, id: 10 })),
    ...over,
  } as unknown as Api
}

const noStripe: StripeClient = createStripeClient({ publishableKey: '' })

function renderSettings(api = fakeApi(), stripe = noStripe) {
  render(<SettingsScreen api={api} stripe={stripe} navigate={vi.fn()} />)
  return api
}

// GH-59: each section lives in a sheet opened from its overview card.
const openSection = async (name: string) =>
  fireEvent.click(await screen.findByRole('button', { name: new RegExp(`^${name}`) }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('lists addresses, cards, preferences and passkeys', async () => {
  renderSettings()
  expect(screen.getByTestId('settings-screen')).toBeDefined()
  await openSection('Addresses')
  expect(await screen.findByRole('button', { name: 'Edit Home address' })).toBeDefined()
  expect(screen.getByRole('button', { name: 'Edit Office address' })).toBeDefined()
  await openSection('Cards')
  expect(screen.getByText(/•••• 4242/)).toBeDefined()
  expect(screen.getByText('Expires 12/28')).toBeDefined()
  await openSection('Preferences')
  expect(screen.getByText('Clothing: M')).toBeDefined()
  expect(screen.getByText('Ariel')).toBeDefined()
  await openSection('Security')
  expect(screen.getByText('This is your only passkey')).toBeDefined()
})

test('empty lists show the empty hints', async () => {
  renderSettings(fakeApi({ listAddresses: vi.fn(async () => []), listPaymentMethods: vi.fn(async () => []) }))
  await openSection('Addresses')
  expect(await screen.findByText('No addresses yet. Add one so the assistant can deliver your orders.')).toBeDefined()
  await openSection('Cards')
  expect(screen.getByText('No cards yet. Add one to pay for orders.')).toBeDefined()
})

test('a load error shows try again, which reloads', async () => {
  const listAddresses = vi.fn().mockRejectedValueOnce(new ApiError(0, 'network', 'x')).mockResolvedValue([home])
  renderSettings(fakeApi({ listAddresses }))
  fireEvent.click(await screen.findByRole('button', { name: 'Try again' }))
  await openSection('Addresses')
  expect(await screen.findByRole('button', { name: 'Edit Home address' })).toBeDefined()
})

test('adds an address', async () => {
  const api = renderSettings()
  await openSection('Addresses')
  fireEvent.click(await screen.findByRole('button', { name: 'Add address' }))
  fireEvent.change(screen.getByLabelText('Full name'), { target: { value: 'Ana Pop' } })
  fireEvent.change(screen.getByLabelText('Phone'), { target: { value: '0700000002' } })
  fireEvent.change(screen.getByLabelText('Street and number'), { target: { value: 'Str. Florilor 7' } })
  fireEvent.change(screen.getByLabelText('City'), { target: { value: 'Brașov' } })
  fireEvent.change(screen.getByLabelText('County'), { target: { value: 'Brașov' } })
  fireEvent.change(screen.getByLabelText('Postal code'), { target: { value: '500001' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save address' }))
  await waitFor(() =>
    expect(api.createAddress).toHaveBeenCalledWith(
      expect.objectContaining({ full_name: 'Ana Pop', phone: '0700000002', postal_code: '500001' }),
    ),
  )
  expect(await screen.findByText('Saved.')).toBeDefined()
})

test('a 422 marks the fields and focuses the first invalid one', async () => {
  const createAddress = vi.fn(async () => {
    throw new ApiError(422, 'validation_error', 'Invalid', [
      { field: 'phone', message: 'Enter a phone number.' },
      { field: 'postal_code', message: 'Postal codes have 6 digits.' },
    ])
  })
  renderSettings(fakeApi({ createAddress }))
  await openSection('Addresses')
  fireEvent.click(await screen.findByRole('button', { name: 'Add address' }))
  fireEvent.click(screen.getByRole('button', { name: 'Save address' }))
  expect(await screen.findByText('Enter a phone number.')).toBeDefined()
  expect(screen.getByText('Postal codes have 6 digits.')).toBeDefined()
  const phone = screen.getByLabelText('Phone')
  expect(phone.getAttribute('aria-invalid')).toBe('true')
  await waitFor(() => expect(document.activeElement).toBe(phone))
})

test('edits an address and makes it default', async () => {
  const api = renderSettings()
  await openSection('Addresses')
  fireEvent.click(await screen.findByRole('button', { name: 'Edit Office address' }))
  expect((screen.getByLabelText('Full name') as HTMLInputElement).value).toBe('Ana Pop')
  fireEvent.change(screen.getByLabelText('City'), { target: { value: 'Turda' } })
  fireEvent.click(screen.getByLabelText('Make this my default address'))
  fireEvent.click(screen.getByRole('button', { name: 'Save address' }))
  await waitFor(() => expect(api.updateAddress).toHaveBeenCalledWith(2, expect.objectContaining({ city: 'Turda' })))
  await waitFor(() => expect(api.setDefaultAddress).toHaveBeenCalledWith(2))
})

test('makes a card primary and removes one after confirming', async () => {
  const api = renderSettings()
  await openSection('Cards')
  fireEvent.click(await screen.findByRole('button', { name: 'Make Mastercard ending 4444 primary' }))
  await waitFor(() => expect(api.setPrimaryPaymentMethod).toHaveBeenCalledWith(6))
  fireEvent.click(await screen.findByRole('button', { name: 'Remove Visa ending 4242' }))
  const dialog = await screen.findByRole('alertdialog')
  fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }))
  await waitFor(() => expect(api.deletePaymentMethod).toHaveBeenCalledWith(5))
})

test('without a Stripe key the card form is unavailable', async () => {
  renderSettings()
  await openSection('Addresses')
  await screen.findByRole('button', { name: 'Edit Home address' })
  await openSection('Cards')
  expect(screen.getByText(/Adding cards is unavailable/)).toBeDefined()
})

test('adds a card through the Payment Element', async () => {
  const mount = vi.fn()
  const fake = {
    elements: vi.fn(() => ({ create: vi.fn(() => ({ mount, destroy: vi.fn() })) })),
    confirmSetup: vi.fn(async () => ({ setupIntent: { id: 'seti_1', status: 'succeeded' } })),
    handleNextAction: vi.fn(),
  }
  const stripe = createStripeClient({ publishableKey: 'pk_test_x', loader: async () => fake })
  const api = renderSettings(fakeApi(), stripe)
  await openSection('Cards')
  fireEvent.click(await screen.findByRole('button', { name: 'Add card' }))
  await waitFor(() => expect(mount).toHaveBeenCalled())
  expect(api.createSetupIntent).toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Save card' }))
  await waitFor(() => expect(api.savePaymentMethod).toHaveBeenCalledWith('seti_1'))
  expect(await screen.findByText(/•••• 1111/)).toBeDefined()
})

test('a card error shows the alert', async () => {
  const fake = {
    elements: vi.fn(() => ({ create: vi.fn(() => ({ mount: vi.fn(), destroy: vi.fn() })) })),
    confirmSetup: vi.fn(async () => ({ error: { message: 'Your card was declined.' } })),
    handleNextAction: vi.fn(),
  }
  const stripe = createStripeClient({ publishableKey: 'pk_test_x', loader: async () => fake })
  renderSettings(fakeApi(), stripe)
  await openSection('Cards')
  fireEvent.click(await screen.findByRole('button', { name: 'Add card' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Save card' }))
  expect(
    await screen.findByText('Couldn’t save the card. Check the details in the form, or try another card.'),
  ).toBeDefined()
})

test('saves preferences with an added size and brand, and a removed one', async () => {
  const api = renderSettings()
  await openSection('Preferences')
  await screen.findByText('Ariel')
  fireEvent.click(screen.getByRole('button', { name: 'Remove brand Ariel' }))
  fireEvent.change(screen.getByLabelText('Add a brand'), { target: { value: 'Philips' } })
  fireEvent.click(screen.getByRole('button', { name: 'Add brand' }))
  fireEvent.change(screen.getByLabelText('Size for'), { target: { value: 'home' } })
  fireEvent.change(screen.getByLabelText('Size'), { target: { value: 'L' } })
  fireEvent.click(screen.getByRole('button', { name: 'Add size' }))
  fireEvent.click(screen.getByRole('button', { name: 'Save preferences' }))
  await waitFor(() =>
    expect(api.putPreferences).toHaveBeenCalledWith({ sizes: { clothing: 'M', home: 'L' }, preferred_brands: ['Philips'] }),
  )
})

test('removing the only passkey asks first', async () => {
  const api = renderSettings()
  await openSection('Security')
  fireEvent.click(await screen.findByRole('button', { name: /Remove passkey/ }))
  const dialog = await screen.findByRole('alertdialog')
  expect(within(dialog).getByText('Remove your only passkey?')).toBeDefined()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Keep passkey' }))
  expect(screen.queryByRole('alertdialog')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /Remove passkey/ }))
  fireEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Remove' }))
  await waitFor(() => expect(api.deletePasskey).toHaveBeenCalledWith(9))
})

test('adds a passkey', async () => {
  vi.stubGlobal('PublicKeyCredential', {
    parseCreationOptionsFromJSON: (o: unknown) => o,
    parseRequestOptionsFromJSON: (o: unknown) => o,
  })
  Object.defineProperty(navigator, 'credentials', {
    configurable: true,
    value: { create: vi.fn(async () => ({ toJSON: () => ({ id: 'n' }) })), get: vi.fn() },
  })
  const api = renderSettings()
  await openSection('Security')
  fireEvent.click(await screen.findByRole('button', { name: 'Add a passkey' }))
  await waitFor(() => expect(api.passkeyRegisterVerify).toHaveBeenCalledWith({ id: 'n' }))
  await waitFor(() => expect(screen.queryByText('This is your only passkey')).toBeNull())
  Object.defineProperty(navigator, 'credentials', { configurable: true, value: undefined })
})

test('the Voice replies switch persists the choice the assistant reads', async () => {
  localStorage.clear()
  renderSettings()
  const toggle = await screen.findByRole('switch', { name: 'Voice replies' })
  expect(toggle.getAttribute('aria-checked')).toBe('true')
  fireEvent.click(toggle)
  expect(toggle.getAttribute('aria-checked')).toBe('false')
  expect(localStorage.getItem('shopy.voiceReplies')).toBe('off')
  localStorage.clear()
})
