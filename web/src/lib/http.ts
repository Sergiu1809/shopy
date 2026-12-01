// fetch with the C-001 error envelope parsed into an ApiError; a network failure is code "network".
export type FieldError = { field: string; message: string }
// One change behind 409 proposal_invalidated (docs/API.md, Proposals).
export type ProposalChange = {
  field: 'price' | 'stock' | 'unavailable' | 'payment_method' | 'order_status' | string
  variant_id?: number
  name?: string
  was?: number | string | null
  now?: number | string | null
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly fields: FieldError[]
  readonly changes?: ProposalChange[]

  constructor(status: number, code: string, message: string, fields: FieldError[] = [], changes?: ProposalChange[]) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fields = fields
    if (changes !== undefined) this.changes = changes
  }
}

function envelope(
  body: unknown,
): { code: string; message: string; fields: FieldError[]; changes?: ProposalChange[] } | null {
  if (typeof body !== 'object' || body === null || !('error' in body)) return null
  const error = (body as { error: unknown }).error
  if (typeof error !== 'object' || error === null) return null
  const { code, message, fields, changes } = error as Record<string, unknown>
  if (typeof code !== 'string' || typeof message !== 'string') return null
  const list = Array.isArray(fields)
    ? fields.filter(
        (f): f is FieldError =>
          typeof f === 'object' && f !== null && typeof f.field === 'string' && typeof f.message === 'string',
      )
    : []
  const changeList = Array.isArray(changes)
    ? changes.filter((c): c is ProposalChange => typeof c === 'object' && c !== null && typeof c.field === 'string')
    : undefined
  return { code, message, fields: list, changes: changeList }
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
    if (parsed) throw new ApiError(response.status, parsed.code, parsed.message, parsed.fields, parsed.changes)
    throw new ApiError(response.status, 'http_error', `HTTP ${response.status}`)
  }
  return body as T
}
