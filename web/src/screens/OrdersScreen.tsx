// Placeholder (GH-40 Step 0); W2 builds DS-shopy-orders here.
import type { Api } from '../lib/api.ts'

export type OrdersScreenProps = { api: Api; navigate: (path: string, replace?: boolean) => void }

export function OrdersScreen(_props: OrdersScreenProps) {
  return <main data-testid="orders-screen" />
}
