import { describe, expect, it } from 'vitest'
import { formChanges, isHttpsUrl, toForm } from './itemForm'
import { basket } from './testData'

describe('formChanges', () => {
  it('sends nothing when nothing changed', () => {
    expect(formChanges(basket, toForm(basket))).toEqual({ changes: {} })
  })

  it('sends only the changed fields, cleaned up', () => {
    const form = { ...toForm(basket), price: '14.9', currency: 'sgd', brand: '  IKEA ',
      shop_url: 'https://www.ikea.com/sg/en/p/fladis-basket-sedge-40322174/' }
    expect(formChanges(basket, form)).toEqual({
      changes: { price: '14.90', brand: 'IKEA',
        shop_url: 'https://www.ikea.com/sg/en/p/fladis-basket-sedge-40322174/' },
    })
  })

  it('treats 14.9 and 14.90 as the same price', () => {
    const priced = { ...basket, price: '14.90' }
    expect(formChanges(priced, { ...toForm(priced), price: '14.9' })).toEqual({ changes: {} })
  })

  it('clears a field when it is emptied', () => {
    const priced = { ...basket, brand: 'IKEA' }
    expect(formChanges(priced, { ...toForm(priced), brand: ' ' })).toEqual({ changes: { brand: null } })
  })

  it.each([
    ['price', 'abc', 'Price must be a number'],
    ['price', '-5', 'Price must be a number'],
    ['price', '1.999', 'Price must be a number'],
    ['currency', 'S$', 'Currency must be 3 letters'],
    ['shop_url', 'http://shopee.sg/x', 'must start with https://'],
    ['shop_url', 'javascript:alert(1)', 'must start with https://'],
    ['product_type', 'spaceship', 'Pick a product type'],
  ])('rejects %s = %s', (key, value, message) => {
    const result = formChanges(basket, { ...toForm(basket), [key]: value })
    expect('error' in result && result.error).toContain(message)
  })

  it('needs a currency when there is a price', () => {
    const noCurrency = { ...basket, currency: null }
    const result = formChanges(noCurrency, { ...toForm(noCurrency), price: '10' })
    expect(result).toEqual({ error: 'Add a currency for the price.' })
  })
})

describe('isHttpsUrl', () => {
  it.each([
    ['https://shopee.sg/x', true],
    ['http://shopee.sg/x', false],
    ['javascript:alert(1)', false],
    ['not a url', false],
    [null, false],
  ])('%s → %s', (value, expected) => {
    expect(isHttpsUrl(value)).toBe(expected)
  })
})
