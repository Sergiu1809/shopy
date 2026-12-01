// Display rules for product cards (A5): prices in RON (en-US digits, GH-40), rating as sent, stock as text.
export type PricedVariant = { price_minor: number; stock: number }

const ron = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export function formatPrice(minor: number): string {
  return `${ron.format(minor / 100)} RON`
}

export function priceLabel(variants: readonly PricedVariant[]): string {
  if (variants.length === 0) return ''
  const prices = variants.map((v) => v.price_minor)
  const lowest = Math.min(...prices)
  const label = formatPrice(lowest)
  return prices.every((p) => p === lowest) ? label : `From ${label}`
}

export function ratingLabel(avg: string | null, count: number): string {
  if (avg === null || count === 0) return 'No reviews yet'
  return `★ ${avg.replace('.', ',')} · ${count} ${count === 1 ? 'review' : 'reviews'}`
}

export function inStock(variants: readonly PricedVariant[]): boolean {
  return variants.some((v) => v.stock > 0)
}
