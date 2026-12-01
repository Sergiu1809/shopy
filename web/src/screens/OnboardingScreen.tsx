// Placeholder (GH-40 Step 0); W1 builds DS-shopy-onboarding-passkey here.
import type { Api } from '../lib/api.ts'

export type OnboardingScreenProps = { api: Api; navigate: (path: string, replace?: boolean) => void }

export function OnboardingScreen(_props: OnboardingScreenProps) {
  return <main data-testid="onboarding-screen" />
}
