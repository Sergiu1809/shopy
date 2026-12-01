// Placeholder (GH-40 Step 0); W1 builds DS-shopy-settings here.
import type { Api } from '../lib/api.ts'
import type { StripeClient } from '../lib/stripe.ts'

export type SettingsScreenProps = { api: Api; stripe: StripeClient; navigate: (path: string, replace?: boolean) => void }

export function SettingsScreen(_props: SettingsScreenProps) {
  return <main data-testid="settings-screen" />
}
