// The bottom sheet (GH-59), the look of the cart sheet: drag handle, title, round close button.
// Closes with the close button, Escape, a tap outside or a swipe down on the handle and title.
// Focus moves into the sheet, Tab stays inside, and focus returns to the opener on close.
// Rendered in a portal on <body>, so a sheet can open a second sheet on top.
import { useEffect, useId, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useKeyboardInset } from '../lib/keyboardInset.ts'
import { CloseIcon } from './icons.tsx'
import './components.css'

export type SheetProps = {
  title: ReactNode
  onClose: () => void
  children: ReactNode
  /** The close button's label. */
  closeLabel?: string
  role?: 'dialog' | 'alertdialog'
  /** The title's heading level (the order sheet keeps its page's h1). */
  level?: 1 | 2
  /** Extra class on the panel (the cart keeps "drawer" for its desktop side panel). */
  className?: string
  describedBy?: string
  testId?: string
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

export function Sheet({ title, onClose, children, closeLabel = 'Close', role = 'dialog', level = 2, className, describedBy, testId }: SheetProps) {
  const titleId = useId()
  const titleRef = useRef<HTMLHeadingElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const close = useRef(onClose)
  const [drag, setDrag] = useState(0)
  const start = useRef<number | null>(null)
  useKeyboardInset()

  useEffect(() => {
    close.current = onClose
  }, [onClose])

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null
    titleRef.current?.focus()
    return () => {
      if (opener && opener.isConnected) opener.focus()
    }
  }, [])

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === 'Escape') {
      e.stopPropagation()
      onClose()
      return
    }
    if (e.key !== 'Tab' || !panel.current) return
    e.stopPropagation()
    const items = Array.from(panel.current.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => panel.current?.contains(el))
    if (items.length === 0) return
    const first = items[0]
    const last = items[items.length - 1]
    const active = document.activeElement
    if (e.shiftKey && (active === first || active === titleRef.current)) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && active === last) {
      e.preventDefault()
      first.focus()
    }
  }

  // Swipe down on the handle and title: past 80 px it closes, otherwise it springs back.
  function onPointerDown(e: PointerEvent) {
    if ((e.target as HTMLElement).closest('button')) return
    start.current = e.clientY
    ;(e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId)
  }
  function onPointerMove(e: PointerEvent) {
    if (start.current !== null) setDrag(Math.max(0, e.clientY - start.current))
  }
  function onPointerUp() {
    if (start.current === null) return
    start.current = null
    if (drag > 80) close.current()
    setDrag(0)
  }

  const Heading = level === 1 ? 'h1' : 'h2'
  return createPortal(
    <div className="sheet-overlay" data-testid="sheet-overlay" onClick={onClose}>
      <div
        ref={panel}
        className={`sheet-panel${className ? ` ${className}` : ''}`}
        role={role}
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={describedBy}
        data-testid={testId}
        style={drag ? { transform: `translateY(${drag}px)`, transition: 'none' } : undefined}
        onKeyDown={onKeyDown}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sheet-grip" onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp}>
          <span className="sheet-handle" aria-hidden="true" />
          <div className="sheet-head">
            <Heading id={titleId} className="sheet-title" tabIndex={-1} ref={titleRef}>
              {title}
            </Heading>
            <button type="button" className="close-btn" aria-label={closeLabel} onClick={onClose}>
              <CloseIcon />
            </button>
          </div>
        </div>
        <div className="sheet-body">{children}</div>
      </div>
    </div>,
    document.body,
  )
}
