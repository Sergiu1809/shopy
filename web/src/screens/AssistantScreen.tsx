// The assistant (DS-shopy-assistant, GH-8), text input only (P3c). GH-40: Cart, Orders and Settings
// nav buttons, the read-only cart drawer and the confirmation sheet. Mic and Add to cart arrive with P5. Everything from the server renders as React text (PATTERN-009).
import { useEffect, useReducer, useRef, useState, type FormEvent } from 'react'
import type { Api } from '../lib/api.ts'
import { initialState, reduce } from '../lib/assistant/reducer.ts'
import { inStock, priceLabel, ratingLabel } from '../lib/format.ts'
import type { StripeClient } from '../lib/stripe.ts'
import type { AssistantClient, ClientEvent } from '../lib/ws/assistantClient.ts'
import { MAX_UTTERANCE_CHARS, type ProductCard } from '../lib/ws/protocol.ts'
import { CartDrawer, itemCount } from './CartDrawer.tsx'
import { ConfirmSheet } from './ConfirmSheet.tsx'

type Props = {
  connect: (onEvent: (event: ClientEvent) => void) => AssistantClient
  // GH-40 Step 0: passed by App for the cart drawer, confirm sheet and nav (W2 uses them).
  api?: Api
  stripe?: StripeClient
  navigate?: (path: string, replace?: boolean) => void
}

function Card({ product }: { product: ProductCard }) {
  const available = inStock(product.variants)
  const nameId = `product-${product.id}-name`
  return (
    <article className="card" aria-labelledby={nameId}>
      <div className="img" aria-hidden="true">
        Product image
      </div>
      <span className="brand">{product.brand}</span>
      <span className="name" id={nameId} lang="ro">
        {product.name}
      </span>
      <span className="meta">{ratingLabel(product.rating_avg, product.rating_count)}</span>
      <span className="price">{priceLabel(product.variants)}</span>
      <span className={available ? 'stock' : 'stock out'}>{available ? 'In stock' : 'Out of stock'}</span>
    </article>
  )
}

export function AssistantScreen({ connect, api, stripe, navigate }: Props) {
  const [state, dispatch] = useReducer(reduce, initialState)
  const [text, setText] = useState('')
  const [cartOpen, setCartOpen] = useState(false)
  // Without a passkey the sheet shows "blocked at checkout" (A3); null while unknown.
  const [hasPasskey, setHasPasskey] = useState<boolean | null>(null)

  useEffect(() => {
    if (!api) return
    let live = true
    api.listPasskeys().then(
      (keys) => live && setHasPasskey(keys.length > 0),
      () => live && setHasPasskey(null),
    )
    return () => {
      live = false
    }
  }, [api])
  const client = useRef<AssistantClient | null>(null)

  useEffect(() => {
    const c = connect((event) => dispatch({ type: 'event', event }))
    client.current = c
    return () => {
      c.close()
      client.current = null
    }
  }, [connect])

  const thinking = state.status === 'thinking'

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (thinking || !client.current) return
    const trimmed = text.trim()
    const turnId = client.current.send(trimmed)
    if (turnId === null) return
    dispatch({ type: 'sent', turnId, text: trimmed })
    setText('')
  }

  const names = new Map(state.products.map((p) => [p.id, p.name]))
  const count = itemCount(state.cart)
  const cartLabel = `Cart, ${count} ${count === 1 ? 'item' : 'items'}`

  return (
    <div className="shell">
      <nav className="nav" aria-label="Main">
        <span className="wordmark">Shopy</span>
        {navigate && (
          <div className="nav-actions">
            <button type="button" className="icon-btn" aria-label={cartLabel} onClick={() => setCartOpen(true)}>
              Cart
              {count > 0 && (
                <span className="count" aria-hidden="true">
                  {count}
                </span>
              )}
            </button>
            <button type="button" className="icon-btn" onClick={() => navigate('/orders')}>
              Orders
            </button>
            <button type="button" className="icon-btn" onClick={() => navigate('/settings')}>
              Settings
            </button>
          </div>
        )}
      </nav>
      <main className="assistant">
        <div className="hero">
          <h1>What can I find for you?</h1>
          <p>Type in Romanian.</p>
        </div>

        {/* The one polite live region (always mounted, so additions are announced). */}
        <section aria-label="Conversation" hidden={state.messages.length === 0}>
          <div className="transcript" aria-live="polite" aria-relevant="additions text">
            {state.messages.map((m) => (
              <p key={m.id} className={`bubble ${m.role}`} lang="ro">
                {m.text}
              </p>
            ))}
          </div>
        </section>

        {state.alert && (
          <div className="alert" role="alert">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              <circle cx="8" cy="8" r="6.5" />
              <path d="M8 4.5v4M8 11v.5" strokeLinecap="round" />
            </svg>
            <p>{state.alert}</p>
          </div>
        )}

        {state.products.length > 0 && (
          <section aria-labelledby="results-title">
            <h2 className="section-title" id="results-title">
              Results
            </h2>
            <div className="cards">
              {state.products.map((p) => (
                <Card key={p.id} product={p} />
              ))}
            </div>
          </section>
        )}

        {state.images.length > 0 && (
          <section aria-labelledby="images-title">
            <h2 className="section-title" id="images-title">
              Images
            </h2>
            {state.images.map((group, i) => (
              <div className="image-group" key={`${group.product_id}-${i}`}>
                {names.has(group.product_id) && (
                  <h3 className="image-group-title" lang="ro">
                    {names.get(group.product_id)}
                  </h3>
                )}
                {group.images.length === 0 ? (
                  <p className="muted">No images for this product.</p>
                ) : (
                  <ul className="tiles">
                    {group.images.map((img) => (
                      <li key={img.id}>
                        <div className="tile" role="img" aria-label={img.alt_text ?? 'Product image'} lang="ro">
                          <span aria-hidden="true">{img.alt_text ?? 'Product image'}</span>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </section>
        )}
      </main>

      <div className="input-bar">
        {thinking && (
          <span className="status">
            <span className="dot" aria-hidden="true" />
            Thinking…
          </span>
        )}
        <form className="composer" onSubmit={onSubmit}>
          <label htmlFor="message" className="visually-hidden">
            Message
          </label>
          <input
            id="message"
            name="message"
            type="text"
            lang="ro"
            autoComplete="off"
            maxLength={MAX_UTTERANCE_CHARS}
            placeholder="Vreau un hanorac negru…"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <button type="submit" className="send-btn" disabled={thinking}>
            Send
          </button>
        </form>
      </div>

      {cartOpen && (
        <CartDrawer cart={state.cart} onClose={() => setCartOpen(false)} hasPasskey={hasPasskey} navigate={navigate} />
      )}
      {state.proposal && api && (
        <ConfirmSheet
          key={state.proposal.proposal.id}
          state={state.proposal}
          dispatch={dispatch}
          api={api}
          stripe={stripe}
          navigate={navigate}
          hasPasskey={hasPasskey}
        />
      )}
    </div>
  )
}
