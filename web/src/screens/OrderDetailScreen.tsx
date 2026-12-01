// Placeholder (GH-40 Step 0); W2 builds DS-shopy-order-detail here.
import type { Api } from '../lib/api.ts'

export type OrderDetailScreenProps = { api: Api; orderId: number; navigate: (path: string, replace?: boolean) => void }

export function OrderDetailScreen(_props: OrderDetailScreenProps) {
  return <main data-testid="order-detail-screen" />
}
