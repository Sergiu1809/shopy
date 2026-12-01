// Voice replies (GH-59): on unless the customer turned them off, in Settings or with the composer
// toggle. Saved in localStorage so both places agree.
const KEY = 'shopy.voiceReplies'

export function getVoiceReplies(): boolean {
  try {
    return localStorage.getItem(KEY) !== 'off'
  } catch {
    return true
  }
}

export function setVoiceReplies(on: boolean): void {
  try {
    if (on) localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, 'off')
  } catch {
    // Private mode: the choice lasts for this page only.
  }
}
