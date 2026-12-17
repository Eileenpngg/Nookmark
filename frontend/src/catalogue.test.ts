import { describe, expect, it } from 'vitest'
import type { Item } from './api'
import { shopName, sourceName, twoDigits, typeCounts, visibleItems } from './catalogue'
import { basket, lamp } from './testData'

const plant: Item = {
  ...basket, id: 3, item_name: 'Calathea Plant', product_type: 'plant', price: '13.74',
  shop_url: 'https://www.lazada.sg/products/calathea-i2048175532.html', created_at: '2026-12-16T10:00:00',
}
const unpriced: Item = { ...basket, id: 4, item_name: 'Woven Rug', product_type: 'rug', price: null,
  created_at: '2026-12-17T10:00:00' }
const all = [basket, lamp, plant, unpriced] // basket: no price; lamp: 79.00

const names = (items: Item[]) => items.map((i) => i.item_name)

describe('shop and source names', () => {
  it.each([
    ['https://shopee.sg/IKEE-Lamp-i.47.50', 'Shopee'],
    ['https://www.lazada.com.my/products/x.html', 'Lazada'],
    ['https://www.ikea.com/sg/en/p/lamp-1/', 'IKEA'],
    ['https://www.hipvan.com/products/x', 'hipvan.com'],
    ['https://notshopee.sg/x', 'notshopee.sg'],
    [null, null],
    ['not a link', null],
  ])('%s → %s', (url, expected) => {
    expect(shopName(url)).toBe(expected)
  })

  it('names where the item was seen', () => {
    expect(sourceName(basket)).toBe('TikTok')
    expect(sourceName({ ...basket, platform: null, url: 'https://www.youtube.com/shorts/x' })).toBe('youtube.com')
    expect(sourceName({ ...basket, platform: null, url: null })).toBeNull()
  })
})

it('counts the product types on the board, in the usual order', () => {
  expect(typeCounts(all)).toEqual([
    { type: 'storage', count: 1 }, { type: 'lighting', count: 1 },
    { type: 'rug', count: 1 }, { type: 'plant', count: 1 },
  ])
  expect(twoDigits(5)).toBe('05')
})

describe('filter, search and sort', () => {
  it('latest first by default', () => {
    expect(names(visibleItems(all, '', '', 'latest'))).toEqual(
      ['Woven Rug', 'Calathea Plant', 'Rattan Floor Lamp', 'Seagrass Basket'])
  })

  it('by price, with unpriced items always last', () => {
    expect(names(visibleItems(all, '', '', 'price-low'))).toEqual(
      ['Calathea Plant', 'Rattan Floor Lamp', 'Seagrass Basket', 'Woven Rug'])
    expect(names(visibleItems(all, '', '', 'price-high')).slice(0, 2)).toEqual(
      ['Rattan Floor Lamp', 'Calathea Plant'])
  })

  it('by type and by search words (name, brand, shop…)', () => {
    expect(names(visibleItems(all, 'plant', '', 'latest'))).toEqual(['Calathea Plant'])
    expect(names(visibleItems(all, '', 'ikea', 'latest'))).toEqual(['Rattan Floor Lamp'])
    expect(names(visibleItems(all, '', 'lazada plant', 'latest'))).toEqual(['Calathea Plant'])
    expect(names(visibleItems(all, '', 'sofa', 'latest'))).toEqual([])
  })
})
