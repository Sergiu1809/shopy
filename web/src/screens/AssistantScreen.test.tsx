import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, test } from 'vitest'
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
    expect(card.textContent).toContain('From 249,99 lei')
    expect(card.textContent).toContain('★ 4,30 · 12 reviews')
    expect(card.textContent).toContain('In stock')
    expect(screen.queryByRole('button', { name: /add to cart/i })).toBeNull()

    expect(screen.getByRole('img', { name: 'Față' })).toBeDefined()
    expect(screen.getByRole('img', { name: 'Product image' })).toBeDefined()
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
