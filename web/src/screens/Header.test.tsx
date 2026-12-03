import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { Header, LOGOUT_EVENT } from './Header.tsx'

beforeEach(() => {
  localStorage.clear()
  document.documentElement.removeAttribute('data-theme')
})
afterEach(cleanup)

describe('header menu (GH-56)', () => {
  test('opens, Escape closes it and focus returns to the menu button', () => {
    render(<Header navigate={vi.fn()} />)
    const button = screen.getByRole('button', { name: 'Menu' })
    expect(button.getAttribute('aria-haspopup')).toBe('true')
    expect(button.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(button)
    expect(button.getAttribute('aria-expanded')).toBe('true')
    expect(document.activeElement).not.toBe(button)
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' })
    expect(button.getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(button)
  })

  test('a menu item navigates and closes the menu', () => {
    const navigate = vi.fn()
    render(<Header navigate={navigate} />)
    const button = screen.getByRole('button', { name: 'Menu' })
    fireEvent.click(button)
    fireEvent.click(screen.getByRole('button', { name: 'Orders' }))
    expect(navigate).toHaveBeenCalledWith('/orders')
    expect(button.getAttribute('aria-expanded')).toBe('false')
  })

  test('theme switch saves the choice and sets data-theme; System clears it', () => {
    render(<Header navigate={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Menu' }))
    fireEvent.click(screen.getByRole('radio', { name: 'Dark' }))
    expect(localStorage.getItem('shopy.theme')).toBe('dark')
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
    fireEvent.click(screen.getByRole('radio', { name: 'System' }))
    expect(localStorage.getItem('shopy.theme')).toBeNull()
    expect(document.documentElement.hasAttribute('data-theme')).toBe(false)
  })
})

describe('log out (GH-60)', () => {
  test('the menu sends the log-out event', () => {
    const heard = vi.fn()
    window.addEventListener(LOGOUT_EVENT, heard)
    render(<Header navigate={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: /menu/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Log out' }))
    expect(heard).toHaveBeenCalledOnce()
    window.removeEventListener(LOGOUT_EVENT, heard)
  })
})
