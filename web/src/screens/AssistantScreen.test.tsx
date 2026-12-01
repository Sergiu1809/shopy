import { API_URL } from '../lib/config.ts'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import type { Api } from '../lib/api.ts'
import { createAssistantClient, type ClientEvent } from '../lib/ws/assistantClient.ts'
import { FakeWebSocket } from '../test/fakeWebSocket.ts'
import { AssistantScreen } from './AssistantScreen.tsx'

const TURN = '0b6a3c1e-2f4d-4a5b-8c7d-9e0f1a2b3c4d'
const XSS = '<img src=x onerror=alert(1)><script>alert(1)</script>'
const flush = () => act(() => new Promise<void>((r) => setTimeout(r, 0)))

function renderScreen() {
  const connect = (onEvent: (e: ClientEvent) => void) =>
    createAssistantClient({
      url: 'ws://api/ws/assistant',
      getToken: async () => 'tok',
      refreshToken: async () => 'tok',
      WebSocketImpl: FakeWebSocket as unknown as typeof WebSocket,
      onEvent,
      newId: () => TURN,
    })
  return render(<AssistantScreen connect={connect} />)
}

async function sendText(text: string): Promise<FakeWebSocket> {
  fireEvent.change(screen.getByLabelText('Message'), { target: { value: text } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  const ws = FakeWebSocket.last()
  if (ws.readyState !== FakeWebSocket.OPEN) ws.open()
  await flush()
  return ws
}

function server(ws: FakeWebSocket, event: Record<string, unknown>) {
  act(() => ws.receive({ v: 1, turn_id: TURN, ...event }))
}

beforeEach(() => FakeWebSocket.reset())
afterEach(cleanup)

const product = {
  id: 12,
  name: 'Hanorac Nike',
  brand: 'Nike',
  rating_avg: '4.30',
  rating_count: 12,
  variants: [
    { id: 31, attributes: { size: 'S' }, price_minor: 24999, stock: 5 },
    { id: 32, attributes: { size: 'M' }, price_minor: 27999, stock: 0 },
  ],
}

describe('assistant screen', () => {
  test('empty state: hero, labelled input, no mic, cart or settings', () => {
    renderScreen()
    expect(screen.getByRole('heading', { level: 1, name: 'What can I find for you?' })).toBeDefined()
    expect(screen.getByText('Type in Romanian.')).toBeDefined()
    expect(screen.getByLabelText('Message')).toBeDefined()
    expect(screen.queryByRole('button', { name: /mic|listening/i })).toBeNull()
    expect(screen.queryByText(/cart/i)).toBeNull()
    expect(screen.queryByRole('link', { name: 'Settings' })).toBeNull()
  })

  test('a turn: transcript, Thinking, reply in the polite live region, cards, images', async () => {
    renderScreen()
    const ws = await sendText('Vreau un hanorac negru')
    expect(ws.sent[1]).toMatchObject({ type: 'text.utterance', text: 'Vreau un hanorac negru' })
    expect(screen.getByText('Vreau un hanorac negru').getAttribute('lang')).toBe('ro')
    expect(screen.getByText('Thinking…')).toBeDefined()
    expect((screen.getByLabelText('Message') as HTMLInputElement).value).toBe('')

    server(ws, { type: 'agent.text.delta', text: 'Hanoracul Nike costă 249,99 lei.' })
    server(ws, { type: 'ui.show_products', products: [product] })
    server(ws, { type: 'ui.show_images', product_id: 12, images: [{ id: 5, alt_text: 'Față', position: 1 }, { id: 6, alt_text: null, position: 2 }] })
    server(ws, { type: 'agent.turn.done', status: 'completed' })

    const live = document.querySelectorAll('[aria-live="polite"]')
    expect(live).toHaveLength(1)
    expect(live[0].textContent).toContain('Hanoracul Nike costă 249,99 lei.')
    expect(screen.queryByText('Thinking…')).toBeNull()

    const card = screen.getByRole('article', { name: 'Hanorac Nike' })
    expect(card.textContent).toContain('Nike')
    expect(card.textContent).toContain('From 249.99 RON')
    expect(card.textContent).toContain('★ 4,30 · 12 reviews')
    expect(card.textContent).toContain('In stock')
    expect(screen.queryByRole('button', { name: /add to cart/i })).toBeNull()

    expect(screen.getByRole('img', { name: 'Față' })).toBeDefined()
    expect(screen.getByRole('img', { name: 'Product image' })).toBeDefined()
  })

  test('GH-53: an image tile loads the image by id from the api', async () => {
    renderScreen()
    const ws = await sendText('Arată-mi poza')
    server(ws, { type: 'ui.show_images', product_id: 12, images: [{ id: 5, alt_text: 'Față', position: 1 }] })
    const img = screen.getByRole('img', { name: 'Față' }) as HTMLImageElement
    expect(img.getAttribute('src')).toBe(`${API_URL}/images/5`)
  })

  test('test 19: an XSS string in the reply and a product name renders as text', async () => {
    const { container } = renderScreen()
    const ws = await sendText('test')
    server(ws, { type: 'agent.text.delta', text: XSS })
    server(ws, { type: 'ui.show_products', products: [{ ...product, name: XSS, brand: XSS }] })
    server(ws, { type: 'agent.turn.done', status: 'completed' })
    expect(container.querySelector('script')).toBeNull()
    expect(container.querySelector('img')).toBeNull()
    expect(screen.getAllByText(XSS).length).toBeGreaterThanOrEqual(2)
  })

  test('limit.reached shows the text and keeps the input usable', async () => {
    renderScreen()
    const ws = await sendText('salut')
    server(ws, { type: 'limit.reached', text: 'Limita zilnică a fost atinsă.' })
    server(ws, { type: 'agent.turn.done', status: 'limit' })
    expect(screen.getByText('Limita zilnică a fost atinsă.')).toBeDefined()
    const input = screen.getByLabelText('Message') as HTMLInputElement
    expect(input.disabled).toBe(false)
    expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).disabled).toBe(false)
  })

  test('an error shows a fixed alert', async () => {
    renderScreen()
    const ws = await sendText('salut')
    server(ws, { type: 'error', code: 'assistant_unavailable', message: 'The assistant is unavailable right now.' })
    server(ws, { type: 'agent.turn.done', status: 'error' })
    expect(screen.getByRole('alert').textContent).toContain('The assistant is unavailable right now. Try again in a moment.')
  })

  test('the input is limited to 500 characters and Enter sends', async () => {
    renderScreen()
    const input = screen.getByLabelText('Message') as HTMLInputElement
    expect(input.maxLength).toBe(500)
    fireEvent.change(input, { target: { value: 'salut' } })
    fireEvent.submit(input.form!)
    expect(FakeWebSocket.instances).toHaveLength(1)
  })
})

describe('assistant screen: cart, orders, settings and the confirmation sheet (GH-40)', () => {
  function renderWithNav(navigate = vi.fn()) {
    const connect = (onEvent: (e: ClientEvent) => void) =>
      createAssistantClient({
        url: 'ws://api/ws/assistant',
        getToken: async () => 'tok',
        refreshToken: async () => 'tok',
        WebSocketImpl: FakeWebSocket as unknown as typeof WebSocket,
        onEvent,
        newId: () => TURN,
      })
    const api = { listPasskeys: vi.fn(async () => [{ id: 1 }]) } as unknown as Api
    render(<AssistantScreen connect={connect} api={api} navigate={navigate} />)
    return navigate
  }

  test('nav buttons: Cart with count opens the drawer; Orders and Settings navigate', async () => {
    const navigate = renderWithNav()
    fireEvent.click(screen.getByRole('button', { name: 'Orders' }))
    expect(navigate).toHaveBeenCalledWith('/orders')
    fireEvent.click(screen.getByRole('button', { name: 'Settings' }))
    expect(navigate).toHaveBeenCalledWith('/settings')
    const ws = await sendText('vreau detergent')
    server(ws, {
      type: 'ui.cart_updated',
      cart: {
        lines: [
          { variant_id: 1, product_id: 1, name: 'Detergent', brand: 'Ariel', attributes: {}, quantity: 2, unit_price_minor: 100, line_total_minor: 200 },
        ],
        subtotal_minor: 200,
        shipping_minor: 0,
        total_minor: 200,
      },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Cart, 2 items' }))
    expect(screen.getByRole('dialog', { name: 'Cart · 2 items' })).toBeDefined()
  })

  test('proposal.created opens the confirmation sheet; Cancel closes it', async () => {
    renderWithNav()
    const ws = await sendText('da')
    server(ws, {
      type: 'proposal.created',
      proposal: {
        id: 7,
        status: 'PROPOSED',
        lines: [],
        subtotal_minor: 0,
        shipping_minor: 0,
        total_minor: 0,
        address: null,
        payment_method: null,
        summary_text: 'Confirmi comanda?',
        expires_at: new Date(Date.now() + 300_000).toISOString(),
      },
    })
    await flush()
    expect(screen.getByRole('dialog', { name: 'Confirm your order' })).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('resumed conversation (D-026)', () => {
  test('renders restored messages; New chat clears them and sends conversation.new', async () => {
    renderScreen()
    const ws = FakeWebSocket.last()
    ws.open()
    await flush()
    act(() =>
      ws.receive({
        type: 'conversation.history',
        v: 1,
        messages: [
          { role: 'user', text: 'Vreau un hanorac' },
          { role: 'assistant', text: 'Ce mărime porți?' },
        ],
      }),
    )
    expect(screen.getByText('Vreau un hanorac')).toBeDefined()
    expect(screen.getByText('Ce mărime porți?')).toBeDefined()

    fireEvent.click(screen.getByRole('button', { name: 'New chat' }))
    expect(ws.sent.at(-1)).toEqual({ type: 'conversation.new', v: 1 })
    expect(screen.queryByText('Vreau un hanorac')).toBeNull()
  })
})
