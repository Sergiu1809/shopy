import { describe, expect, test } from 'vitest'
import { pickMimeType } from './recorder.ts'

describe('pickMimeType', () => {
  test('Safari: audio/mp4', () => {
    expect(pickMimeType((t) => t === 'audio/mp4')).toBe('audio/mp4')
  })
  test('elsewhere: audio/webm', () => {
    expect(pickMimeType((t) => t.startsWith('audio/webm'))).toBe('audio/webm')
  })
  test('neither: null', () => {
    expect(pickMimeType(() => false)).toBeNull()
  })
})
