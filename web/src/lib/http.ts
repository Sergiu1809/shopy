// fetch with the C-001 error envelope parsed into an ApiError; a network failure is code "network".
export type FieldError = { field: string; message: string }

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly fields: FieldError[]

  constructor(status: number, code: string, message: string, fields: FieldError[] = []) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fields = fields
  }
}

function envelope(body: unknown): { code: string; message: string; fields: FieldError[] } | null {
  if (typeof body !== 'object' || body === null || !('error' in body)) return null
  const error = (body as { error: unknown }).error
  if (typeof error !== 'object' || error === null) return null
  const { code, message, fields } = error as Record<string, unknown>
  if (typeof code !== 'string' || typeof message !== 'string') return null
  const list = Array.isArray(fields)
    ? fields.filter(
        (f): f is FieldError =>
          typeof f === 'object' && f !== null && typeof f.field === 'string' && typeof f.message === 'string',
      )
    : []
  return { code, message, fields: list }
}

export async function apiFetch<T>(
  url: string,
  init: RequestInit = {},
  fetchImpl: typeof fetch = (...args) => fetch(...args),
): Promise<T> {
  let response: Response
  try {
    response = await fetchImpl(url, init)
  } catch {
    throw new ApiError(0, 'network', 'Network error.')
  }
  if (response.status === 204) return undefined as T
  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    body = null
  }
  if (!response.ok) {
    const parsed = envelope(body)
    if (parsed) throw new ApiError(response.status, parsed.code, parsed.message, parsed.fields)
    throw new ApiError(response.status, 'http_error', `HTTP ${response.status}`)
  }
  return body as T
}
