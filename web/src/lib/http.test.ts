import { describe, expect, test } from 'vitest'
import { ApiError, apiFetch } from './http.ts'

function respond(status: number, body?: unknown): typeof fetch {
  return async () =>
    new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    })
}

describe('apiFetch', () => {
  test('returns the JSON body', async () => {
    expect(await apiFetch('/x', {}, respond(200, { a: 1 }))).toEqual({ a: 1 })
  })

  test('204 returns undefined', async () => {
    expect(await apiFetch('/x', {}, respond(204))).toBeUndefined()
  })

  test('parses the error envelope', async () => {
    const body = {
      error: { code: 'validation_error', message: 'Invalid input.', fields: [{ field: 'email', message: 'Invalid email address.' }] },
    }
    const err = await apiFetch('/x', {}, respond(422, body)).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 422, code: 'validation_error', message: 'Invalid input.' })
    expect((err as ApiError).fields).toEqual([{ field: 'email', message: 'Invalid email address.' }])
  })

  test('a body without the envelope still gives an ApiError', async () => {
    const err = await apiFetch('/x', {}, async () => new Response('oops', { status: 502 })).catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 502, code: 'http_error', fields: [] })
  })

  test('a network failure gives code network', async () => {
    const failing: typeof fetch = async () => {
      throw new TypeError('Failed to fetch')
    }
    const err = await apiFetch('/x', {}, failing).catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 0, code: 'network' })
  })

  test('keeps changes from the envelope (proposal_invalidated)', async () => {
    const changes = [{ variant_id: 31, name: 'Hanorac', field: 'price', was: 24999, now: 26999 }]
    const error = await apiFetch('/x', {}, respond(409, { error: { code: 'proposal_invalidated', message: 'm', changes } })).catch(
      (e: unknown) => e,
    )
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).changes).toEqual(changes)
  })

  test('changes is undefined when the envelope has none', async () => {
    const error = await apiFetch('/x', {}, respond(404, { error: { code: 'not_found', message: 'm' } })).catch((e: unknown) => e)
    expect((error as ApiError).changes).toBeUndefined()
  })
})
