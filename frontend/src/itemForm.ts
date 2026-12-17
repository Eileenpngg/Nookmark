// Turns the edit form into the smallest PATCH body, with the same checks the API makes,
// so the user sees a clear message before anything is sent.
import { PRODUCT_TYPES, type Item, type ItemChanges, type ProductType } from './api'

export type FormValues = {
  item_name: string
  product_type: string
  brand: string
  price: string
  currency: string
  shop_url: string
  board_id: string // '' = not on a board
}

export function toForm(item: Item): FormValues {
  return {
    item_name: item.item_name ?? '',
    product_type: item.product_type ?? '',
    brand: item.brand ?? '',
    price: item.price ?? '',
    currency: item.currency ?? '',
    shop_url: item.shop_url ?? '',
    board_id: item.board_id === null ? '' : String(item.board_id),
  }
}

type Result = { changes: ItemChanges } | { error: string }

export function formChanges(item: Item, form: FormValues): Result {
  const text = (value: string) => value.trim() || null

  const item_name = text(form.item_name)
  const brand = text(form.brand)
  const product_type = (text(form.product_type) as ProductType | null)
  const currency = text(form.currency)?.toUpperCase() ?? null
  const shop_url = text(form.shop_url)
  const priceText = text(form.price)
  const board_id = form.board_id ? Number(form.board_id) : null

  if (item_name && item_name.length > 200) return { error: 'Name is too long (max 200).' }
  if (brand && brand.length > 60) return { error: 'Brand is too long (max 60).' }
  if (product_type && !PRODUCT_TYPES.includes(product_type)) return { error: 'Pick a product type.' }
  if (priceText && !/^\d{1,8}(\.\d{1,2})?$/.test(priceText)) {
    return { error: 'Price must be a number like 14.90.' }
  }
  if (currency && !/^[A-Z]{3}$/.test(currency)) return { error: 'Currency must be 3 letters, like SGD.' }
  if (priceText && !currency) return { error: 'Add a currency for the price.' }
  if (shop_url && !isHttpsUrl(shop_url)) return { error: 'Shop link must start with https://' }

  const price = priceText === null ? null : Number(priceText).toFixed(2)
  const samePrice = price === null || item.price === null
    ? price === item.price
    : Number(price) === Number(item.price)

  const changes: ItemChanges = {}
  if (item_name !== item.item_name) changes.item_name = item_name
  if (brand !== item.brand) changes.brand = brand
  if (product_type !== item.product_type) changes.product_type = product_type
  if (!samePrice) changes.price = price
  if (currency !== item.currency) changes.currency = currency
  if (shop_url !== item.shop_url) changes.shop_url = shop_url
  if (board_id !== item.board_id) changes.board_id = board_id
  return { changes }
}

export function isHttpsUrl(value: string | null): value is string {
  if (!value) return false
  try {
    return new URL(value).protocol === 'https:'
  } catch {
    return false
  }
}
