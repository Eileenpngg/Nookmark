// The board page's filters, search and sort. All in the browser: a board's items are loaded once.
import { PRODUCT_TYPES, type Item, type ProductType } from './api'

export type Sort = 'latest' | 'price-low' | 'price-high' | 'name'

export const SORTS: { value: Sort; label: string }[] = [
  { value: 'latest', label: 'Sort by latest' },
  { value: 'price-low', label: 'Price: low to high' },
  { value: 'price-high', label: 'Price: high to low' },
  { value: 'name', label: 'Name: A to Z' },
]

const SHOPS: [RegExp, string][] = [
  [/(^|\.)shopee\.(sg|com\.my)$/, 'Shopee'],
  [/(^|\.)lazada\.(sg|com\.my)$/, 'Lazada'],
  [/(^|\.)ikea\.com$/, 'IKEA'],
]

/** "Shopee", "Lazada", "IKEA", another shop's host name, or null without a shop link. */
export function shopName(url: string | null): string | null {
  if (!url) return null
  try {
    const host = new URL(url).hostname
    return SHOPS.find(([pattern]) => pattern.test(host))?.[1] ?? host.replace(/^www\./, '')
  } catch {
    return null
  }
}

/** "TikTok", "Instagram", or the site's name, for the "Seen on …" link. */
export function sourceName(item: Item): string | null {
  if (item.platform === 'tiktok') return 'TikTok'
  if (item.platform === 'instagram') return 'Instagram'
  if (!item.url) return null
  try {
    return new URL(item.url).hostname.replace(/^www\./, '')
  } catch {
    return null
  }
}

export const displayName = (item: Item) => item.item_name || item.title || 'Untitled item'

/** Product types that are on this board, in the usual order, with how many of each. */
export function typeCounts(items: Item[]): { type: ProductType; count: number }[] {
  return PRODUCT_TYPES
    .map((type) => ({ type, count: items.filter((i) => i.product_type === type).length }))
    .filter((t) => t.count > 0)
}

export const twoDigits = (n: number) => String(n).padStart(2, '0')

export function visibleItems(items: Item[], type: ProductType | '', search: string, sort: Sort): Item[] {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean)
  const matches = (item: Item) => {
    const text = [item.item_name, item.title, item.brand, item.colour, item.material, item.style,
      item.product_type, shopName(item.shop_url)].filter(Boolean).join(' ').toLowerCase()
    return words.every((w) => text.includes(w))
  }
  const shown = items.filter((i) => (!type || i.product_type === type) && matches(i))
  const price = (i: Item) => (i.price === null ? null : Number(i.price))
  // Items without a price always go last when sorting by price.
  const byPrice = (direction: 1 | -1) => (a: Item, b: Item) => {
    const pa = price(a)
    const pb = price(b)
    if (pa === null || pb === null) return (pa === null ? 1 : 0) - (pb === null ? 1 : 0)
    return (pa - pb) * direction
  }
  const sorters: Record<Sort, (a: Item, b: Item) => number> = {
    latest: (a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id,
    'price-low': byPrice(1),
    'price-high': byPrice(-1),
    name: (a, b) => displayName(a).localeCompare(displayName(b)),
  }
  return [...shown].sort(sorters[sort])
}
