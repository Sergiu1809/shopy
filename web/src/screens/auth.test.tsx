import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, test, vi } from 'vitest'
import { ApiError } from '../lib/http.ts'
import { LoginScreen, SignupScreen } from './AuthScreens.tsx'

afterEach(cleanup)

function fakeSession(result: () => Promise<void>) {
  return { login: vi.fn(result), register: vi.fn(result) }
}

function fill(email: string, password: string) {
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: password } })
}

describe('log in', () => {
  test('labelled fields; success navigates to /app', async () => {
    const session = fakeSession(async () => {})
    const navigate = vi.fn()
    render(<LoginScreen session={session} navigate={navigate} />)
    expect(screen.getByRole('heading', { level: 1, name: 'Log in' })).toBeDefined()
    fill('ana@example.com', 'Secret123')
    fireEvent.click(screen.getByRole('button', { name: 'Log in' }))
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/app'))
    expect(session.login).toHaveBeenCalledWith('ana@example.com', 'Secret123')
  })

  test('401 shows the server text, keeps the email, clears and focuses the password', async () => {
    const session = fakeSession(async () => {
      throw new ApiError(401, 'invalid_credentials', 'Invalid email or password.')
    })
    render(<LoginScreen session={session} navigate={vi.fn()} />)
    fill('ana@example.com', 'wrong')
    fireEvent.click(screen.getByRole('button', { name: 'Log in' }))
    expect((await screen.findByRole('alert')).textContent).toContain('Invalid email or password.')
    expect((screen.getByLabelText('Email') as HTMLInputElement).value).toBe('ana@example.com')
    const password = screen.getByLabelText('Password') as HTMLInputElement
    expect(password.value).toBe('')
    expect(document.activeElement).toBe(password)
  })

  test('a network error shows the fixed text', async () => {
    const session = fakeSession(async () => {
      throw new ApiError(0, 'network', 'Network error.')
    })
    render(<LoginScreen session={session} navigate={vi.fn()} />)
    fill('a@b.ro', 'x')
    fireEvent.click(screen.getByRole('button', { name: 'Log in' }))
    expect((await screen.findByRole('alert')).textContent).toContain(
      'Something went wrong. Check your connection and try again.',
    )
  })

  test('inputs are disabled while the request runs', async () => {
    let release = () => {}
    const session = fakeSession(() => new Promise<void>((r) => (release = r)))
    render(<LoginScreen session={session} navigate={vi.fn()} />)
    fill('a@b.ro', 'x')
    fireEvent.click(screen.getByRole('button', { name: 'Log in' }))
    expect(await screen.findByRole('button', { name: 'Logging in…' })).toBeDefined()
    expect((screen.getByLabelText('Email') as HTMLInputElement).disabled).toBe(true)
    release()
  })
})

describe('sign up', () => {
  test('422 fields show under their inputs and focus the first invalid one', async () => {
    const session = fakeSession(async () => {
      throw new ApiError(422, 'validation_error', 'Invalid input.', [
        { field: 'email', message: 'Invalid email address.' },
        { field: 'password', message: 'Password must contain at least one uppercase letter and one digit.' },
      ])
    })
    render(<SignupScreen session={session} navigate={vi.fn()} />)
    expect(screen.getByRole('heading', { level: 1, name: 'Create your account' })).toBeDefined()
    fill('ana@', 'secret123')
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByText('Invalid email address.')).toBeDefined()
    const email = screen.getByLabelText('Email')
    expect(email.getAttribute('aria-invalid')).toBe('true')
    expect(screen.getByLabelText('Password').getAttribute('aria-invalid')).toBe('true')
    expect(document.activeElement).toBe(email)
  })

  test('409 shows the server text with a log-in link', async () => {
    const session = fakeSession(async () => {
      throw new ApiError(409, 'email_taken', 'This email is already registered.')
    })
    render(<SignupScreen session={session} navigate={vi.fn()} />)
    fill('ana@example.com', 'Secret123')
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('This email is already registered.')
    expect(screen.getByRole('link', { name: 'Log in instead' })).toBeDefined()
  })

  test('429 shows the server text', async () => {
    const session = fakeSession(async () => {
      throw new ApiError(429, 'rate_limited', 'Too many requests. Try again later.')
    })
    render(<SignupScreen session={session} navigate={vi.fn()} />)
    fill('ana@example.com', 'Secret123')
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect((await screen.findByRole('alert')).textContent).toContain('Too many requests. Try again later.')
  })
})
