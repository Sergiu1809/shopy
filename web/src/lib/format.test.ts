import { describe, expect, test } from 'vitest'
import { formatPrice, inStock, priceLabel, ratingLabel } from './format.ts'

describe('format', () => {
  test('price in lei, ro-RO', () => {
    expect(formatPrice(24999)).toBe('249,99 lei')
    expect(formatPrice(500)).toBe('5,00 lei')
    expect(formatPrice(1234567)).toBe('12.345,67 lei')
  })

  test('one price, or the lowest with From', () => {
    expect(priceLabel([{ price_minor: 24999, stock: 1 }])).toBe('249,99 lei')
    expect(priceLabel([{ price_minor: 24999, stock: 1 }, { price_minor: 24999, stock: 0 }])).toBe('249,99 lei')
    expect(priceLabel([{ price_minor: 30000, stock: 1 }, { price_minor: 19999, stock: 0 }])).toBe('From 199,99 lei')
    expect(priceLabel([])).toBe('')
  })

  test('rating as sent, with a decimal comma', () => {
    expect(ratingLabel('4.30', 12)).toBe('★ 4,30 · 12 reviews')
    expect(ratingLabel('5.00', 1)).toBe('★ 5,00 · 1 review')
    expect(ratingLabel(null, 0)).toBe('No reviews yet')
  })

  test('in stock when any variant has stock', () => {
    expect(inStock([{ price_minor: 1, stock: 0 }, { price_minor: 1, stock: 2 }])).toBe(true)
    expect(inStock([{ price_minor: 1, stock: 0 }])).toBe(false)
  })
})
