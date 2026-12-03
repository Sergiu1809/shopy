// The customer header (GH-56): "Shopy" wordmark and one round menu button. The popover holds
// Assistant, New chat, Cart (count), Orders, Settings and the theme switch. It stays mounted
// (inert while closed) so it can fade out; Escape, an outside tap, an item or a route change
// close it, and focus returns to the button.
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { getTheme, setTheme, type Theme } from '../lib/theme.ts'
import './Header.css'

type Props = {
  navigate?: (path: string, replace?: boolean) => void
  /** The assistant screen only: starts a new conversation. */
  onNewChat?: () => void
  newChatDisabled?: boolean
  /** The assistant screen only: opens the cart drawer. */
  cart?: { count: number; onOpen: () => void }
}

const THEMES: { value: Theme; label: string }[] = [
  { value: 'system', label: 'System' },
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
]

// App listens for it and ends the session (GH-60).
export const LOGOUT_EVENT = 'shopy:logout'

export function Header({ navigate, onNewChat, newChatDisabled, cart }: Props) {
  const [open, setOpen] = useState(false)
  const [theme, setThemeState] = useState<Theme>(getTheme)
  const [scrolled, setScrolled] = useState(false)
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const wrap = useRef<HTMLDivElement>(null)
  const panelId = useId()

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 0)
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  function close(returnFocus = true) {
    setOpen(false)
    if (returnFocus) button.current?.focus()
  }

  useEffect(() => {
    if (!open) return
    panel.current?.querySelector<HTMLElement>('button:not(:disabled), input:checked')?.focus()
    const outside = (e: PointerEvent) => {
      if (wrap.current && !wrap.current.contains(e.target as Node)) setOpen(false)
    }
    const routed = () => setOpen(false)
    document.addEventListener('pointerdown', outside)
    window.addEventListener('popstate', routed)
    return () => {
      document.removeEventListener('pointerdown', outside)
      window.removeEventListener('popstate', routed)
    }
  }, [open])

  function onKeyDown(e: KeyboardEvent) {
    if (!open) return
    if (e.key === 'Escape') {
      e.stopPropagation()
      close()
      return
    }
    if (e.key !== 'Tab' || !panel.current) return
    // Focus trap: the menu button and the panel's controls.
    const items = [
      button.current,
      ...panel.current.querySelectorAll<HTMLElement>('button:not(:disabled), input:checked'),
    ].filter((el): el is HTMLElement => !!el)
    const first = items[0]
    const last = items[items.length - 1]
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault()
      first.focus()
    }
  }

  function go(path: string) {
    close(false)
    navigate?.(path)
  }

  function pickTheme(t: Theme) {
    setTheme(t)
    setThemeState(t)
  }

  const count = cart?.count ?? 0
  const cartLabel = `Cart, ${count} ${count === 1 ? 'item' : 'items'}`

  return (
    <header className={scrolled ? 'header scrolled' : 'header'}>
      <span className="wordmark">Shopy</span>
      <div className="menu-wrap" ref={wrap} onKeyDown={onKeyDown}>
        <button
          ref={button}
          type="button"
          className="menu-btn"
          aria-label="Menu"
          aria-haspopup="true"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => (open ? close() : (setThemeState(getTheme()), setOpen(true)))}
        >
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M4 7h16M4 12h16M4 17h16" />
          </svg>
          {count > 0 && <span className="badge-dot" aria-hidden="true" />}
        </button>
        <div id={panelId} ref={panel} className={open ? 'menu open' : 'menu'} inert={!open}>
          <nav aria-label="Main">
            <ul className="menu-list">
              {navigate && (
                <li>
                  <button type="button" className="menu-item" onClick={() => go('/app')}>
                    Assistant
                  </button>
                </li>
              )}
              {onNewChat && (
                <li>
                  <button
                    type="button"
                    className="menu-item"
                    disabled={newChatDisabled}
                    onClick={() => {
                      close(false)
                      onNewChat()
                    }}
                  >
                    New chat
                  </button>
                </li>
              )}
              {navigate && cart && (
                <li>
                  <button
                    type="button"
                    className="menu-item"
                    aria-label={cartLabel}
                    onClick={() => {
                      close(false)
                      cart.onOpen()
                    }}
                  >
                    Cart
                    {count > 0 && (
                      <span className="count" aria-hidden="true">
                        {count}
                      </span>
                    )}
                  </button>
                </li>
              )}
              {navigate && (
                <>
                  <li>
                    <button type="button" className="menu-item" onClick={() => go('/orders')}>
                      Orders
                    </button>
                  </li>
                  <li>
                    <button type="button" className="menu-item" onClick={() => go('/settings')}>
                      Settings
                    </button>
                  </li>
                  <li>
                    <button
                      type="button"
                      className="menu-item"
                      onClick={() => {
                        setOpen(false)
                        window.dispatchEvent(new Event(LOGOUT_EVENT))
                      }}
                    >
                      Log out
                    </button>
                  </li>
                </>
              )}
            </ul>
          </nav>
          <fieldset className="theme-switch">
            <legend>Appearance</legend>
            <div className="segmented">
              {THEMES.map((t) => (
                <label key={t.value}>
                  <input
                    type="radio"
                    name={`${panelId}-theme`}
                    value={t.value}
                    checked={theme === t.value}
                    onChange={() => pickTheme(t.value)}
                  />
                  <span>{t.label}</span>
                </label>
              ))}
            </div>
          </fieldset>
        </div>
      </div>
    </header>
  )
}
