// The assistant (DS-shopy-assistant, GH-8). GH-53: the mic (Listening / Thinking / Speaking),
// spoken replies through Web Audio, Stop (turn.cancel + flush) and a voice-replies toggle; text stays. GH-40: Cart, Orders and Settings
// nav buttons, the read-only cart drawer and the confirmation sheet. Add to cart arrives later. Everything from the server renders as React text (PATTERN-009).
import { useEffect, useReducer, useRef, useState, type FormEvent } from 'react'
import type { Api } from '../lib/api.ts'
import { API_URL } from '../lib/config.ts'
import { initialState, reduce } from '../lib/assistant/reducer.ts'
import { inStock, priceLabel, ratingLabel } from '../lib/format.ts'
import { createAudioPlayer, type AudioPlayer } from '../lib/voice/player.ts'
import { startRecording, voiceSupported, type Recorder } from '../lib/voice/recorder.ts'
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

type Zoom = { src: string; alt: string } | null

function Card({ product, api, onZoom }: { product: ProductCard; api?: Api; onZoom: (z: Zoom) => void }) {
  const available = inStock(product.variants)
  const nameId = `product-${product.id}-name`
  const [image, setImage] = useState<{ id: number; alt_text: string | null } | null>(null)
  useEffect(() => {
    let live = true
    api?.getProductImages?.(product.id).then(
      (r) => { if (live && r.images.length > 0) setImage(r.images[0]) },
      () => {},
    )
    return () => { live = false }
  }, [api, product.id])
  const src = image ? `${API_URL}/images/${image.id}` : null
  return (
    <article className="card" aria-labelledby={nameId}>
      {src && image ? (
        <button type="button" className="img img-button" onClick={() => onZoom({ src, alt: image.alt_text ?? product.name })} aria-label={`Enlarge photo of ${product.name}`}>
          <img src={src} alt={image.alt_text ?? product.name} lang="ro" />
        </button>
      ) : (
        <div className="img" aria-hidden="true">
          Product image
        </div>
      )}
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

const NO_SPEECH_MS = 8000

export function AssistantScreen({ connect, api, stripe, navigate }: Props) {
  const [state, dispatch] = useReducer(reduce, initialState)
  const [text, setText] = useState('')
  const [cartOpen, setCartOpen] = useState(false)
  const [zoom, setZoom] = useState<Zoom>(null)
  useEffect(() => {
    if (!zoom) return
    const close = (e: KeyboardEvent) => { if (e.key === 'Escape') setZoom(null) }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [zoom])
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
  // GH-53: voice. Only where the browser can record and play (never in jsdom).
  const [voice] = useState(voiceSupported)
  const [speakReplies, setSpeakReplies] = useState(true)
  const [listening, setListening] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const audioCtx = useRef<AudioContext | null>(null)
  const recorder = useRef<(Recorder & { bargeIn: boolean }) | null>(null)
  const speakRef = useRef(speakReplies)
  useEffect(() => {
    speakRef.current = speakReplies
  }, [speakReplies])

  // Created inside a tap, so iOS lets it play.
  function context(): AudioContext {
    if (!audioCtx.current) audioCtx.current = new AudioContext()
    if (audioCtx.current.state === 'suspended') void audioCtx.current.resume()
    return audioCtx.current
  }
  const [audioPlayer] = useState<AudioPlayer | null>(() => (voice ? createAudioPlayer(context, setSpeaking) : null))
  const player = useRef(audioPlayer)
  // GH-52: the assistant message of a spoken turn shows only what has been played so far,
  // until the turn is done and playback ends (then the whole text, also for the live region).
  const [voiced, setVoiced] = useState<string | null>(null)
  const [shown, setShown] = useState<Record<string, string>>({})
  const displayed = (m: { id: string; text: string }) =>
    m.id === voiced && (state.status === 'thinking' || speaking) ? (shown[m.id] ?? '') : m.text

  useEffect(() => {
    const c = connect((event) => {
      if (event.type === 'agent.audio.chunk') {
        // GH-52: the sentence appears as it starts playing.
        const id = `${event.turn_id}:assistant`
        const line = event.text
        if (speakRef.current)
          player.current?.play(event.audio, line ? () => setShown((s) => ({ ...s, [id]: s[id] ? `${s[id]} ${line}` : line })) : undefined)
        return
      }
      dispatch({ type: 'event', event })
    })
    client.current = c
    c.open()
    return () => {
      c.close()
      client.current = null
      recorder.current?.stop()
      player.current?.flush()
    }
  }, [connect])

  const thinking = state.status === 'thinking'

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (thinking || !client.current) return
    const trimmed = text.trim()
    const speak = voice && speakReplies
    if (speak) context()
    const turnId = client.current.send(trimmed, speak)
    if (turnId === null) return
    player.current?.flush()
    setVoiced(speak ? `${turnId}:assistant` : null)
    dispatch({ type: 'sent', turnId, text: trimmed })
    setText('')
  }

  // Hands-free (GH-53): the first mic tap starts conversation mode; after each reply the mic
  // listens again (not while the confirmation sheet is open); a tap, Stop or ~8 s of silence ends it.
  const [conversing, setConversing] = useState(false)
  const starting = useRef(false)
  // A dropped recorder changes no state by itself: bump re-renders so hands-free resumes.
  const [, bump] = useState(0)
  useEffect(() => {
    if (conversing && !thinking && !speaking && !listening && !state.proposal && !starting.current && !recorder.current) void listen(true)
  })

  // Barge-in (GH-53, brief §9.4): while the assistant speaks in conversation mode, keep
  // listening; the user's speech stops playback, cancels the turn and becomes the next turn.
  // Never while the confirmation sheet (Face ID) is open.
  const turnRef = useRef(state.turnId)
  useEffect(() => {
    turnRef.current = state.turnId
  }, [state.turnId])
  useEffect(() => {
    if (!conversing || !speaking || listening || state.proposal || starting.current || recorder.current) return
    void listen(false, () => {
      if (turnRef.current) client.current?.cancel(turnRef.current)
      player.current?.flush()
      setListening(true)
    })
  })
  useEffect(() => {
    // Playback ended (or the sheet opened) without barge-in: drop the waiting recorder.
    if ((!speaking || state.proposal) && !listening && recorder.current?.bargeIn) recorder.current.cancel()
  })

  async function onMic() {
    if (listening || conversing) {
      setConversing(false)
      recorder.current?.stop()
      return
    }
    if (thinking || !client.current) return
    player.current?.flush()
    setConversing(true)
    await listen(false)
  }

  async function listen(auto: boolean, onBargeIn?: () => void) {
    starting.current = true
    try {
      const rec = await startRecording(context(), auto ? NO_SPEECH_MS : undefined, onBargeIn)
      recorder.current = { ...rec, bargeIn: !!onBargeIn }
      if (!onBargeIn) setListening(true)
      starting.current = false
      const recording = await rec.done
      recorder.current = null
      setListening(false)
      bump((n) => n + 1)
      if (!recording && !onBargeIn) setConversing(false)
      if (!recording || !client.current) return
      const speak = speakRef.current
      const turnId = client.current.sendAudio(recording.audio, recording.mimeType, recording.durationMs, speak)
      setVoiced(speak ? `${turnId}:assistant` : null)
      dispatch({ type: 'sent', turnId, text: '…' })
    } catch {
      starting.current = false
      recorder.current = null
      setListening(false)
      setConversing(false)
    }
  }

  function onStop() {
    setConversing(false)
    recorder.current?.stop()
    if (state.turnId) client.current?.cancel(state.turnId)
    player.current?.flush()
  }

  function toggleSpeak() {
    if (speakReplies) player.current?.flush()
    setSpeakReplies(!speakReplies)
  }

  const names = new Map(state.products.map((p) => [p.id, p.name]))
  const count = itemCount(state.cart)
  const cartLabel = `Cart, ${count} ${count === 1 ? 'item' : 'items'}`

  return (
    <div className="shell">
      <nav className="nav" aria-label="Main">
        <span className="wordmark">Shopy</span>
        <button
          type="button"
          className="icon-btn"
          disabled={thinking}
          onClick={() => {
            player.current?.flush()
            dispatch({ type: 'new_chat' })
            client.current?.newChat()
          }}
        >
          New chat
        </button>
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
          <p>{voice ? 'Speak or type in Romanian.' : 'Type in Romanian.'}</p>
        </div>

        {/* The one polite live region (always mounted, so additions are announced). */}
        <section aria-label="Conversation" hidden={state.messages.length === 0}>
          <div className="transcript" aria-live="polite" aria-relevant="additions text">
            {state.messages.map((m) => (
              <p key={m.id} className={`bubble ${m.role}`} lang="ro">
                {displayed(m)}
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
                        <button type="button" className="tile-button" onClick={() => setZoom({ src: `${API_URL}/images/${img.id}`, alt: img.alt_text ?? 'Product image' })} aria-label="Enlarge photo">
                          <img className="tile" src={`${API_URL}/images/${img.id}`} alt={img.alt_text ?? 'Product image'} lang="ro" />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </section>
        )}

        {state.products.length > 0 && (
          <section aria-labelledby="results-title">
            <h2 className="section-title" id="results-title">
              Results
            </h2>
            <div className="cards">
              {state.products.map((p) => (
                <Card key={p.id} product={p} api={api} onZoom={setZoom} />
              ))}
            </div>
          </section>
        )}

        {zoom && (
          <div className="lightbox" role="dialog" aria-modal="true" aria-label="Photo" onClick={() => setZoom(null)}>
            <img src={zoom.src} alt={zoom.alt} lang="ro" />
            <button type="button" className="lightbox-close" onClick={() => setZoom(null)} aria-label="Close photo">×</button>
          </div>
        )}
      </main>

      <div className="input-bar">
        {(listening || thinking || speaking) && (
          <span className="status" role="status">
            <span className="dot" aria-hidden="true" />
            {listening ? 'Listening…' : thinking ? 'Thinking…' : 'Speaking…'}
          </span>
        )}
        {voice && (
          <div className="voice-bar">
            <button type="button" className="icon-btn" aria-pressed={speakReplies} onClick={toggleSpeak}>
              Voice replies {speakReplies ? 'on' : 'off'}
            </button>
            {(thinking || speaking) && (
              <button type="button" className="icon-btn" onClick={onStop}>
                Stop
              </button>
            )}
          </div>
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
          {voice && (
            <button
              type="button"
              className="send-btn"
              aria-label={listening ? 'Stop listening' : 'Mic'}
              aria-pressed={listening}
              disabled={thinking && !listening}
              onClick={() => void onMic()}
            >
              {listening ? 'Done' : 'Mic'}
            </button>
          )}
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
