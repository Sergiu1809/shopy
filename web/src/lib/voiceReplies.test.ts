import { afterEach, expect, test } from 'vitest'
import { getVoiceReplies, setVoiceReplies } from './voiceReplies.ts'

afterEach(() => localStorage.clear())

test('voice replies are on by default', () => {
  expect(getVoiceReplies()).toBe(true)
})

test('the choice persists in localStorage', () => {
  setVoiceReplies(false)
  expect(localStorage.getItem('shopy.voiceReplies')).toBe('off')
  expect(getVoiceReplies()).toBe(false)
  setVoiceReplies(true)
  expect(getVoiceReplies()).toBe(true)
})
