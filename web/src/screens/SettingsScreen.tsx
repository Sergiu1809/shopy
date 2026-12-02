// Settings (GH-40, DS-shopy-settings; GH-59 cards and sheets): an overview of four cards, each
// opening a sheet: addresses (CRUD, default, 422 field errors), cards (Stripe Payment Element via
// SetupIntent, primary, remove), preferences (sizes, brands), security (passkeys); then
// Appearance and Voice replies. Server strings render as React text (PATTERN-009).
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import type { AddressInput, Api, CategorySlug, PaymentMethod, Passkey, Preferences, SavedAddress } from '../lib/api.ts'
import { ApiError } from '../lib/http.ts'
import type { StripeClient } from '../lib/stripe.ts'
import { WebAuthnCancelled, register } from '../lib/webauthn/index.ts'
import { Sheet } from '../components/Sheet.tsx'
import { Banner, Card, Chip, IconButton, Pill, Tag } from '../components/ui.tsx'
import { CardIcon, ChevronIcon, FaceIdIcon, PencilIcon, PinIcon, PlusIcon, SlidersIcon, TrashIcon } from '../components/icons.tsx'
import { getTheme, setTheme, type Theme } from '../lib/theme.ts'
import { getVoiceReplies, setVoiceReplies } from '../lib/voiceReplies.ts'
import { Header } from './Header.tsx'
import './SettingsScreen.css'

export type SettingsScreenProps = { api: Api; stripe: StripeClient; navigate: (path: string, replace?: boolean) => void }

type Loaded = { addresses: SavedAddress[]; cards: PaymentMethod[]; prefs: Preferences; passkeys: Passkey[] }

const CATEGORIES: [CategorySlug, string][] = [
  ['clothing', 'Clothing'],
  ['laundry-and-cleaning', 'Laundry and cleaning'],
  ['cosmetics-and-personal-care', 'Cosmetics and personal care'],
  ['small-electronics', 'Small electronics'],
  ['home', 'Home'],
]

const BRANDS: Record<string, [string, string]> = {
  visa: ['Visa', 'VISA'],
  mastercard: ['Mastercard', 'MC'],
  amex: ['American Express', 'AMEX'],
}
function brandName(brand: string): string {
  return BRANDS[brand]?.[0] ?? brand.charAt(0).toUpperCase() + brand.slice(1)
}
function brandShort(brand: string): string {
  return BRANDS[brand]?.[1] ?? brand.slice(0, 4).toUpperCase()
}

function day(iso: string): string {
  return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(iso))
}

const FIELDS: { name: keyof AddressInput; label: string; autoComplete: string; type?: string; inputMode?: 'numeric' }[] = [
  { name: 'label', label: 'Label (optional)', autoComplete: 'off' },
  { name: 'full_name', label: 'Full name', autoComplete: 'name' },
  { name: 'phone', label: 'Phone', autoComplete: 'tel', type: 'tel' },
  { name: 'street', label: 'Street and number', autoComplete: 'address-line1' },
  { name: 'city', label: 'City', autoComplete: 'address-level2' },
  { name: 'county', label: 'County', autoComplete: 'address-level1' },
  { name: 'postal_code', label: 'Postal code', autoComplete: 'postal-code', inputMode: 'numeric' },
]
type Draft = Record<keyof AddressInput, string>
const EMPTY: Draft = { label: '', full_name: '', phone: '', street: '', city: '', county: '', postal_code: '' }

const LOAD_ERROR = 'Couldn’t load your settings. Check your connection and try again.'
const SAVE_ERROR = 'Couldn’t save. Check your connection and try again.'

function AlertIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="8" cy="8" r="6.5" />
      <path d="M8 4.5v4M8 11v.5" />
    </svg>
  )
}

function ErrorAlert({ children }: { children: React.ReactNode }) {
  return (
    <div className="alert" role="alert">
      <AlertIcon />
      <div>{children}</div>
    </div>
  )
}

function SaveButton({ busy, label, type = 'submit', onClick }: { busy: boolean; label: string; type?: 'submit' | 'button'; onClick?: () => void }) {
  return (
    <button type={type} className="primary-btn" aria-disabled={busy || undefined} aria-busy={busy || undefined} onClick={onClick}>
      {busy ? (
        <>
          <span className="spinner" aria-hidden="true" />
          Saving…
        </>
      ) : (
        label
      )}
    </button>
  )
}

function Confirm(props: { id: string; title: string; text: string; keep: string; onKeep: () => void; onRemove: () => void }) {
  return (
    <Sheet title={props.title} role="alertdialog" describedBy={`${props.id}-d`} onClose={props.onKeep}>
      <p id={`${props.id}-d`} className="sheet-text">
        {props.text}
      </p>
      <div className="actions">
        <Pill variant="danger" onClick={props.onRemove}>
          Remove
        </Pill>
        <Pill onClick={props.onKeep}>{props.keep}</Pill>
      </div>
    </Sheet>
  )
}

type Section = 'addresses' | 'cards' | 'prefs' | 'security'

const THEMES: { value: Theme; label: string }[] = [
  { value: 'system', label: 'System' },
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
]

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`
}

function summaries(data: Loaded): Record<Section, string> {
  const def = data.addresses.find((a) => a.is_default)
  const primary = data.cards.find((c) => c.is_primary)
  const sizes = Object.keys(data.prefs.sizes).length
  const brands = data.prefs.preferred_brands.length
  return {
    addresses:
      data.addresses.length === 0
        ? 'No addresses yet'
        : def
          ? `Default: ${def.label || def.street}${data.addresses.length > 1 ? ` · ${data.addresses.length} saved` : ''}`
          : plural(data.addresses.length, 'address', 'addresses'),
    cards:
      data.cards.length === 0
        ? 'No cards yet'
        : primary
          ? `${brandName(primary.brand)} ending ${primary.last4}${data.cards.length > 1 ? ` · ${data.cards.length} saved` : ''}`
          : plural(data.cards.length, 'card', 'cards'),
    prefs: sizes + brands === 0 ? 'No sizes or brands yet' : `${plural(sizes, 'size', 'sizes')} · ${plural(brands, 'brand', 'brands')}`,
    security: data.passkeys.length === 0 ? 'Face ID is not set up' : `Face ID · ${plural(data.passkeys.length, 'passkey', 'passkeys')}`,
  }
}

const SECTIONS: { id: Section; title: string; icon: ReactNode }[] = [
  { id: 'addresses', title: 'Addresses', icon: <PinIcon /> },
  { id: 'cards', title: 'Cards', icon: <CardIcon /> },
  { id: 'prefs', title: 'Preferences', icon: <SlidersIcon /> },
  { id: 'security', title: 'Security', icon: <FaceIdIcon /> },
]

export function SettingsScreen({ api, stripe, navigate }: SettingsScreenProps) {
  const [data, setData] = useState<Loaded | null>(null)
  const [loadError, setLoadError] = useState(false)
  const [saved, setSaved] = useState(false)

  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    Promise.all([api.listAddresses(), api.listPaymentMethods(), api.getPreferences(), api.listPasskeys()]).then(
      ([addresses, cards, prefs, passkeys]) => {
        if (live) setData({ addresses, cards, prefs, passkeys })
      },
      () => {
        if (live) setLoadError(true)
      },
    )
    return () => {
      live = false
    }
  }, [api, attempt])

  const update = (patch: Partial<Loaded>) => setData((d) => (d ? { ...d, ...patch } : d))
  const done = () => setSaved(true)
  const [open, setOpen] = useState<Section | null>(null)
  const [theme, setThemeState] = useState<Theme>(getTheme)
  const [voiceReplies, setVoiceState] = useState(getVoiceReplies)

  const savedBanner = saved && (
    <Banner tone="success" role="status">
      <p>Saved.</p>
    </Banner>
  )
  const sum = data ? summaries(data) : null
  const section = SECTIONS.find((x) => x.id === open)

  return (
    <div className="shell settings-shell">
      <Header navigate={navigate} />
      <main data-testid="settings-screen" className="settings inner">
        <h1>Settings</h1>
        {!open && savedBanner}
        {loadError && (
          <ErrorAlert>
            <p>{LOAD_ERROR}</p>
            <button type="button" className="link-btn" onClick={() => (setLoadError(false), setAttempt((n) => n + 1))}>
              Try again
            </button>
          </ErrorAlert>
        )}
        {data && sum && (
          <ul className="overview">
            {SECTIONS.map((x) => (
              <li key={x.id}>
                <Card className="overview-card" onClick={() => (setSaved(false), setOpen(x.id))}>
                  <span className="overview-icon" aria-hidden="true">
                    {x.icon}
                  </span>
                  <span className="overview-text">
                    <span className="overview-title">{x.title}</span>
                    <span className="overview-sub">{sum[x.id]}</span>
                  </span>
                  <span className="overview-chevron" aria-hidden="true">
                    <ChevronIcon />
                  </span>
                </Card>
              </li>
            ))}
          </ul>
        )}
        <div className="ui-card settings-extra">
          <fieldset className="extra-row stacked">
            <legend className="extra-title">Appearance</legend>
            <div className="ui-segmented">
              {THEMES.map((t) => (
                <label key={t.value}>
                  <input
                    type="radio"
                    name="settings-theme"
                    value={t.value}
                    checked={theme === t.value}
                    onChange={() => (setTheme(t.value), setThemeState(t.value))}
                  />
                  <span>{t.label}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <div className="extra-row">
            <span className="extra-text">
              <span className="extra-title" id="voice-replies-label">
                Voice replies
              </span>
              <span className="overview-sub">The assistant reads its replies aloud.</span>
            </span>
            <button
              type="button"
              role="switch"
              className="ui-switch"
              aria-checked={voiceReplies}
              aria-labelledby="voice-replies-label"
              onClick={() => (setVoiceReplies(!voiceReplies), setVoiceState(!voiceReplies))}
            />
          </div>
        </div>
      </main>
      {data && section && (
        <Sheet title={section.title} onClose={() => (setOpen(null), setSaved(false))}>
          {savedBanner}
          {open === 'addresses' && <Addresses api={api} addresses={data.addresses} onChange={(addresses) => update({ addresses })} onSaved={done} />}
          {open === 'cards' && <Cards api={api} stripe={stripe} cards={data.cards} onChange={(cards) => update({ cards })} onSaved={done} />}
          {open === 'prefs' && <PreferencesSection api={api} prefs={data.prefs} onSaved={(prefs) => (update({ prefs }), done())} />}
          {open === 'security' && <Passkeys api={api} passkeys={data.passkeys} onChange={(passkeys) => update({ passkeys })} onSaved={done} />}
        </Sheet>
      )}
    </div>
  )
}

// ---- Addresses ----

function Addresses(props: {
  api: Api
  addresses: SavedAddress[]
  onChange: (a: SavedAddress[]) => void
  onSaved: () => void
}) {
  const { api, addresses, onChange, onSaved } = props
  const [editing, setEditing] = useState<SavedAddress | 'new' | null>(null)

  return (
    <>
      <p className="sheet-text">The default address is used for every order unless you tell the assistant another one.</p>
      {addresses.length === 0 ? (
        <p className="sheet-text">No addresses yet. Add one so the assistant can deliver your orders.</p>
      ) : (
        <ul className="item-list">
          {addresses.map((a) => {
            const name = a.label || a.street
            return (
              <li key={a.id} className="ui-card item">
                <div className="main">
                  <div className="title">
                    {name}
                    {a.is_default && <Tag>Default</Tag>}
                  </div>
                  <div className="sub">
                    {a.full_name} · {a.phone}
                    <br />
                    {a.street}
                    <br />
                    {a.city}, {a.county} {a.postal_code}
                  </div>
                </div>
                <IconButton label={`Edit ${name} address`} onClick={() => setEditing(a)}>
                  <PencilIcon />
                </IconButton>
              </li>
            )
          })}
        </ul>
      )}
      <Pill variant="primary" className="add-pill" aria-expanded={editing === 'new'} onClick={() => setEditing('new')}>
        <PlusIcon />
        Add address
      </Pill>
      {editing && (
        <AddressForm
          key={editing === 'new' ? 'new' : editing.id}
          api={api}
          address={editing === 'new' ? null : editing}
          onCancel={() => setEditing(null)}
          onDone={(next) => {
            onChange(next(addresses))
            setEditing(null)
            onSaved()
          }}
        />
      )}
    </>
  )
}

function AddressForm(props: {
  api: Api
  address: SavedAddress | null
  onCancel: () => void
  onDone: (next: (list: SavedAddress[]) => SavedAddress[]) => void
}) {
  const { api, address, onCancel, onDone } = props
  const [draft, setDraft] = useState<Draft>(() =>
    address ? Object.fromEntries(FIELDS.map((f) => [f.name, address[f.name] ?? ''])) as Draft : EMPTY,
  )
  const [makeDefault, setMakeDefault] = useState(address?.is_default ?? false)
  const [errors, setErrors] = useState<Partial<Record<keyof AddressInput, string>>>({})
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const refs = useRef<Partial<Record<keyof AddressInput, HTMLInputElement | null>>>({})
  const [focusFirst, setFocusFirst] = useState(0)

  useEffect(() => {
    if (focusFirst === 0) return
    const first = FIELDS.find((f) => errors[f.name])
    if (first) refs.current[first.name]?.focus()
  }, [focusFirst, errors])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    const body: AddressInput = {
      label: draft.label.trim() || null,
      full_name: draft.full_name,
      phone: draft.phone,
      street: draft.street,
      city: draft.city,
      county: draft.county,
      postal_code: draft.postal_code,
    }
    try {
      let saved = address ? await api.updateAddress(address.id, body) : await api.createAddress(body)
      if (makeDefault && !saved.is_default) saved = await api.setDefaultAddress(saved.id)
      onDone((list) => {
        const others = (a: SavedAddress) => (saved.is_default ? { ...a, is_default: false } : a)
        return address ? list.map((a) => (a.id === saved.id ? saved : others(a))) : [...list.map(others), saved]
      })
    } catch (e) {
      if (e instanceof ApiError && e.status === 422 && e.fields.length > 0) {
        const map: Partial<Record<keyof AddressInput, string>> = {}
        for (const f of e.fields) {
          const name = f.field.split('.').pop() as keyof AddressInput
          if (FIELDS.some((x) => x.name === name) && !map[name]) map[name] = f.message
        }
        setErrors(map)
        setFocusFirst((n) => n + 1)
        if (Object.keys(map).length === 0) setError(e.message)
      } else {
        setError(e instanceof ApiError && e.status !== 0 ? e.message : SAVE_ERROR)
      }
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (!address) return
    setConfirming(false)
    try {
      await api.deleteAddress(address.id)
      onDone((list) => list.filter((a) => a.id !== address.id))
    } catch (e) {
      setError(e instanceof ApiError && e.status !== 0 ? e.message : SAVE_ERROR)
    }
  }

  const input = (f: (typeof FIELDS)[number]) => {
    const id = `a-${f.name}`
    const err = errors[f.name]
    return (
      <div className="field" key={f.name}>
        <label htmlFor={id}>{f.label}</label>
        <input
          id={id}
          ref={(el) => {
            refs.current[f.name] = el
          }}
          type={f.type ?? 'text'}
          inputMode={f.inputMode}
          autoComplete={f.autoComplete}
          value={draft[f.name]}
          aria-invalid={err ? true : undefined}
          aria-describedby={err ? `${id}-err` : undefined}
          onChange={(e) => {
            const value = e.target.value
            setDraft((d) => ({ ...d, [f.name]: value }))
          }}
        />
        {err && (
          <p className="field-error" id={`${id}-err`}>
            <AlertIcon />
            <span>{err}</span>
          </p>
        )}
      </div>
    )
  }

  const byName = Object.fromEntries(FIELDS.map((f) => [f.name, f])) as Record<keyof AddressInput, (typeof FIELDS)[number]>
  return (
    <Sheet title={address ? 'Edit address' : 'New address'} onClose={onCancel}>
      <form className="settings-form" onSubmit={submit} noValidate>
        {error && (
          <ErrorAlert>
            <p>{error}</p>
          </ErrorAlert>
        )}
        {input(byName.label)}
        {input(byName.full_name)}
        {input(byName.phone)}
        {input(byName.street)}
        <div className="two">
          {input(byName.city)}
          {input(byName.county)}
        </div>
        {input(byName.postal_code)}
        <label className="check">
          <input type="checkbox" checked={makeDefault} disabled={address?.is_default} onChange={(e) => setMakeDefault(e.target.checked)} />
          Make this my default address
        </label>
        <div className="actions">
          <SaveButton busy={busy} label="Save address" />
          {address && (
            <Pill className="danger-text" onClick={() => setConfirming(true)}>
              Remove address
            </Pill>
          )}
        </div>
      </form>
      {address && confirming && (
        <Confirm
          id="addr-del"
          title="Remove this address?"
          text="The assistant won’t deliver to it any more."
          keep="Keep address"
          onKeep={() => setConfirming(false)}
          onRemove={() => void remove()}
        />
      )}
    </Sheet>
  )
}

// ---- Cards ----

type MountedElement = { mount(el: HTMLElement): void; destroy?: () => void }

function Cards(props: { api: Api; stripe: StripeClient; cards: PaymentMethod[]; onChange: (c: PaymentMethod[]) => void; onSaved: () => void }) {
  const { api, stripe, cards, onChange, onSaved } = props
  const [adding, setAdding] = useState(false)
  const [confirmId, setConfirmId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function makePrimary(id: number) {
    setError(null)
    try {
      const card = await api.setPrimaryPaymentMethod(id)
      onChange(cards.map((c) => (c.id === card.id ? card : { ...c, is_primary: false })))
      onSaved()
    } catch {
      setError(SAVE_ERROR)
    }
  }

  async function remove(id: number) {
    setConfirmId(null)
    setError(null)
    try {
      await api.deletePaymentMethod(id)
      onChange(cards.filter((c) => c.id !== id))
      onSaved()
    } catch {
      setError(SAVE_ERROR)
    }
  }

  return (
    <>
      {error && (
        <ErrorAlert>
          <p>{error}</p>
        </ErrorAlert>
      )}
      {cards.length === 0 ? (
        <p className="sheet-text">No cards yet. Add one to pay for orders.</p>
      ) : (
        <ul className="item-list">
          {cards.map((c) => {
            const name = brandName(c.brand)
            return (
              <li key={c.id} className="ui-card item">
                <span className="card-icon" aria-hidden="true">
                  {brandShort(c.brand)}
                </span>
                <div className="main">
                  <div className="title">
                    {name} •••• {c.last4}
                    {c.is_primary && <Tag>Primary</Tag>}
                  </div>
                  <div className="sub">
                    Expires {String(c.exp_month).padStart(2, '0')}/{String(c.exp_year % 100).padStart(2, '0')}
                  </div>
                  {!c.is_primary && (
                    <Pill className="small make-primary" aria-label={`Make ${name} ending ${c.last4} primary`} onClick={() => void makePrimary(c.id)}>
                      Make primary
                    </Pill>
                  )}
                </div>
                <IconButton label={`Remove ${name} ending ${c.last4}`} tone="danger" onClick={() => setConfirmId(c.id)}>
                  <TrashIcon />
                </IconButton>
              </li>
            )
          })}
        </ul>
      )}
      <Pill variant="primary" className="add-pill" disabled={!stripe.available} aria-expanded={adding} onClick={() => setAdding(true)}>
        <PlusIcon />
        Add card
      </Pill>
      <p className="sheet-text">
        {stripe.available
          ? 'The confirmation sheet always shows which card will be charged. Cards are never added by voice.'
          : 'Adding cards is unavailable right now: payments are not configured.'}
      </p>
      {confirmId !== null && (
        <Confirm
          id="card-del"
          title="Remove this card?"
          text="You can add it again later."
          keep="Keep card"
          onKeep={() => setConfirmId(null)}
          onRemove={() => void remove(confirmId)}
        />
      )}
      {adding && stripe.available && (
        <CardForm
          api={api}
          stripe={stripe}
          onCancel={() => setAdding(false)}
          onDone={(card) => {
            onChange([...cards.filter((c) => c.id !== card.id).map((c) => (card.is_primary ? { ...c, is_primary: false } : c)), card])
            setAdding(false)
            onSaved()
          }}
        />
      )}
    </>
  )
}

const CARD_ERROR = 'Couldn’t save the card. Check the details in the form, or try another card.'

function CardForm(props: { api: Api; stripe: StripeClient; onCancel: () => void; onDone: (c: PaymentMethod) => void }) {
  const { api, stripe, onCancel, onDone } = props
  const host = useRef<HTMLDivElement>(null)
  const elements = useRef<unknown>(null)
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    let element: MountedElement | null = null
    ;(async () => {
      try {
        const { client_secret } = await api.createSetupIntent()
        const s = await stripe.load()
        if (!live) return
        const els = s.elements({ clientSecret: client_secret }) as { create(type: 'payment'): MountedElement }
        element = els.create('payment')
        if (host.current) element.mount(host.current)
        elements.current = els
        setReady(true)
      } catch {
        if (live) setError(SAVE_ERROR)
      }
    })()
    return () => {
      live = false
      element?.destroy?.()
    }
  }, [api, stripe])

  async function save() {
    if (busy || !elements.current) return
    setBusy(true)
    setError(null)
    try {
      const result = await stripe.confirmSetup(elements.current)
      if ('error' in result) {
        setError(CARD_ERROR)
        return
      }
      onDone(await api.savePaymentMethod(result.setupIntentId))
    } catch {
      setError(CARD_ERROR)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet title="Add card" onClose={onCancel}>
      {error && (
        <ErrorAlert>
          <p>{error}</p>
        </ErrorAlert>
      )}
      <div className="payment-element" ref={host} aria-busy={!ready || undefined} />
      <SaveButton busy={busy} label="Save card" type="button" onClick={() => void save()} />
      <p className="lock">Test mode · payments by Stripe</p>
    </Sheet>
  )
}

// ---- Preferences ----

function PreferencesSection(props: { api: Api; prefs: Preferences; onSaved: (p: Preferences) => void }) {
  const { api, onSaved } = props
  const [prefs, setPrefs] = useState<Preferences>(props.prefs)
  const [sizeFor, setSizeFor] = useState<CategorySlug>('clothing')
  const [size, setSize] = useState('')
  const [brand, setBrand] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function addSize() {
    const value = size.trim()
    if (!value) return
    setPrefs((p) => ({ ...p, sizes: { ...p.sizes, [sizeFor]: value } }))
    setSize('')
  }
  function removeSize(slug: CategorySlug) {
    setPrefs((p) => {
      const sizes = { ...p.sizes }
      delete sizes[slug]
      return { ...p, sizes }
    })
  }
  function addBrand() {
    const value = brand.trim()
    if (!value) return
    setPrefs((p) => (p.preferred_brands.includes(value) ? p : { ...p, preferred_brands: [...p.preferred_brands, value] }))
    setBrand('')
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      onSaved(await api.putPreferences(prefs))
    } catch (e) {
      setError(e instanceof ApiError && e.status !== 0 ? e.message : SAVE_ERROR)
    } finally {
      setBusy(false)
    }
  }

  const sizes = CATEGORIES.filter(([slug]) => prefs.sizes[slug])
  return (
    <form className="settings-form" onSubmit={submit}>
      <p className="sheet-text">The assistant uses these only when they matter for what you ask.</p>
      {error && (
        <ErrorAlert>
          <p>{error}</p>
        </ErrorAlert>
      )}
      <fieldset>
        <legend className="legend">Sizes</legend>
        {sizes.length > 0 && (
          <ul className="ui-chips">
            {sizes.map(([slug, label]) => (
              <Chip key={slug} removeLabel={`Remove size ${label}: ${prefs.sizes[slug]}`} onRemove={() => removeSize(slug)}>
                {`${label}: ${prefs.sizes[slug]}`}
              </Chip>
            ))}
          </ul>
        )}
        <div className="add-inline">
          <label htmlFor="p-size-kind" className="visually-hidden">
            Size for
          </label>
          <select id="p-size-kind" value={sizeFor} onChange={(e) => setSizeFor(e.target.value as CategorySlug)}>
            {CATEGORIES.map(([slug, label]) => (
              <option key={slug} value={slug}>
                {label}
              </option>
            ))}
          </select>
          <label htmlFor="p-size" className="visually-hidden">
            Size
          </label>
          <input id="p-size" className="short" placeholder="Size" value={size} onChange={(e) => setSize(e.target.value)} />
          <IconButton label="Add size" tone="accent" onClick={addSize}>
            <PlusIcon />
          </IconButton>
        </div>
      </fieldset>
      <fieldset>
        <legend className="legend">Favourite brands</legend>
        {prefs.preferred_brands.length > 0 && (
          <ul className="ui-chips">
            {prefs.preferred_brands.map((b) => (
              <Chip
                key={b}
                removeLabel={`Remove brand ${b}`}
                onRemove={() => setPrefs((p) => ({ ...p, preferred_brands: p.preferred_brands.filter((x) => x !== b) }))}
              >
                {b}
              </Chip>
            ))}
          </ul>
        )}
        <div className="add-inline">
          <label htmlFor="p-brand" className="visually-hidden">
            Add a brand
          </label>
          <input id="p-brand" autoComplete="off" placeholder="Add a brand, e.g. Ariel" value={brand} onChange={(e) => setBrand(e.target.value)} />
          <IconButton label="Add brand" tone="accent" onClick={addBrand}>
            <PlusIcon />
          </IconButton>
        </div>
      </fieldset>
      <div className="sticky-save">
        <SaveButton busy={busy} label="Save preferences" />
      </div>
    </form>
  )
}

// ---- Passkeys ----

function Passkeys(props: { api: Api; passkeys: Passkey[]; onChange: (p: Passkey[]) => void; onSaved: () => void }) {
  const { api, passkeys, onChange, onSaved } = props
  const [confirmId, setConfirmId] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const only = passkeys.length === 1

  async function add() {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const options = await api.passkeyRegisterOptions()
      const credential = await register(options)
      const key = await api.passkeyRegisterVerify(credential)
      onChange([...passkeys, key])
      onSaved()
    } catch (e) {
      setError(
        e instanceof WebAuthnCancelled
          ? 'The passkey wasn’t added. It was cancelled or took too long.'
          : 'Something went wrong. Check your connection and try again.',
      )
    } finally {
      setBusy(false)
    }
  }

  async function remove(id: number) {
    setConfirmId(null)
    setError(null)
    try {
      await api.deletePasskey(id)
      onChange(passkeys.filter((p) => p.id !== id))
      onSaved()
    } catch {
      setError(SAVE_ERROR)
    }
  }

  return (
    <>
      <p className="sheet-text">A passkey confirms every order with Face ID.</p>
      {error && (
        <ErrorAlert>
          <p>{error}</p>
        </ErrorAlert>
      )}
      {only && (
        <Banner tone="warning">
          <p>
            <strong>This is your only passkey</strong>Without it you can’t place orders. Add another passkey before you remove this one.
          </p>
        </Banner>
      )}
      {passkeys.length > 0 && (
        <ul className="item-list">
          {passkeys.map((p) => {
            const added = day(p.created_at)
            return (
              <li key={p.id} className="ui-card item">
                <span className="item-icon" aria-hidden="true">
                  <FaceIdIcon />
                </span>
                <div className="main">
                  <div className="title">Passkey</div>
                  <div className="sub">
                    Added {added} · {p.last_used_at ? `last used ${day(p.last_used_at)}` : 'never used'}
                  </div>
                </div>
                <IconButton label={`Remove passkey added ${added}`} tone="danger" onClick={() => setConfirmId(p.id)}>
                  <TrashIcon />
                </IconButton>
              </li>
            )
          })}
        </ul>
      )}
      <Pill variant="primary" className="add-pill" disabled={busy} onClick={() => void add()}>
        {!busy && <PlusIcon />}
        {busy ? 'Waiting for Face ID…' : 'Add a passkey'}
      </Pill>
      {confirmId !== null &&
        (only ? (
          <Confirm
            id="pk-del"
            title="Remove your only passkey?"
            text="You won’t be able to place orders until you set up Face ID again."
            keep="Keep passkey"
            onKeep={() => setConfirmId(null)}
            onRemove={() => void remove(confirmId)}
          />
        ) : (
          <Confirm
            id="pk-del"
            title="Remove this passkey?"
            text="That device won’t be able to confirm orders any more."
            keep="Keep passkey"
            onKeep={() => setConfirmId(null)}
            onRemove={() => void remove(confirmId)}
          />
        ))}
    </>
  )
}
