// Display rules for product cards (A5): prices in lei (ro-RO), rating as sent, stock as text.
export type PricedVariant = { price_minor: number; stock: number }

const lei = new Intl.NumberFormat('ro-RO', { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: true })

export function formatPrice(minor: number): string {
  return `${lei.format(minor / 100)} lei`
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
