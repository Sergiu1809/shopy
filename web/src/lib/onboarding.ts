// The passkey onboarding prompt shows at most once per tab (GH-40 A3): "Not now", or the
// first automatic redirect, sets this sessionStorage flag.
export const ONBOARDING_SKIPPED_KEY = 'shopy.onboarding.skipped'

export function onboardingSkipped(): boolean {
  try {
    return sessionStorage.getItem(ONBOARDING_SKIPPED_KEY) !== null
  } catch {
    return false
  }
}

export function skipOnboarding(): void {
  try {
    sessionStorage.setItem(ONBOARDING_SKIPPED_KEY, '1')
  } catch {
    // Storage blocked: the prompt may show again, nothing else breaks.
  }
}
