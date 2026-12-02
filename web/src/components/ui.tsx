// Shared pieces (GH-59): Card, Pill, IconButton, Chip, Banner. One radius, spacing and motion
// on every screen; styles in components.css.
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { CloseIcon, InfoIcon } from './icons.tsx'
import './components.css'

/** A soft rounded surface. With onClick it is one big tappable button. */
export function Card({ children, onClick, className = '', label }: { children: ReactNode; onClick?: () => void; className?: string; label?: string }) {
  if (onClick)
    return (
      <button type="button" className={`ui-card tappable ${className}`} onClick={onClick} aria-label={label}>
        {children}
      </button>
    )
  return <div className={`ui-card ${className}`}>{children}</div>
}

type Tone = 'accent' | 'success' | 'warning' | 'danger' | 'neutral'

/** A tinted label ("Default", "Primary", an order status). Not a button. */
export function Tag({ children, tone = 'accent' }: { children: ReactNode; tone?: Tone }) {
  return <span className={`ui-tag ${tone}`}>{children}</span>
}

/** A pill-shaped button: "primary" (blue fill) or "soft" (grey fill, blue text). */
export function Pill({ variant = 'soft', className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'soft' | 'danger' }) {
  return <button type="button" {...props} className={`ui-pill ${variant} ${className}`} />
}

/** A 44 px round icon button; label is its accessible name. */
export function IconButton({ label, children, tone, className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string; tone?: 'danger' | 'accent' }) {
  return (
    <button type="button" {...props} aria-label={label} className={`ui-icon-btn ${tone ?? ''} ${className}`}>
      {children}
    </button>
  )
}

/** A removable chip (a size, a brand). */
export function Chip({ children, removeLabel, onRemove }: { children: ReactNode; removeLabel: string; onRemove: () => void }) {
  return (
    <li className="ui-chip">
      <span>{children}</span>
      <button type="button" aria-label={removeLabel} onClick={onRemove}>
        <CloseIcon />
      </button>
    </li>
  )
}

/** A soft tinted notice. */
export function Banner({ children, tone = 'accent', role }: { children: ReactNode; tone?: Tone; role?: 'alert' | 'status' }) {
  return (
    <div className={`ui-banner ${tone}`} role={role}>
      <InfoIcon />
      <div>{children}</div>
    </div>
  )
}
