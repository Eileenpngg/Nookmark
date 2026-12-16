// All calls to the backend go through here. The frontend holds no business logic.
const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8100'

export type Health = { status: string; database: string }

// Same list as backend/app/enums.py.
export const PRODUCT_TYPES = [
  'seating', 'table', 'bed', 'storage', 'lighting', 'rug', 'textiles',
  'decor', 'plant', 'kitchen', 'bathroom', 'outdoor', 'other',
] as const
export type ProductType = (typeof PRODUCT_TYPES)[number]

export type Item = {
  id: number
  url: string | null
  platform: string | null
  title: string | null
  thumbnail_url: string | null
  item_name: string | null
  product_type: ProductType | null
  colour: string | null
  material: string | null
  style: string | null
  brand: string | null
  search_phrase: string | null
  country: 'MY' | 'SG' | null
  currency: string | null
  price: string | null // the API sends money as a string ("14.90") so no float rounding
  shop_url: string | null
  has_image: boolean
  created_at: string
}

// The fields the API lets you change (PATCH /items/{id}). null clears a field.
export type ItemChanges = Partial<
  Pick<Item, 'title' | 'item_name' | 'product_type' | 'brand' | 'price' | 'currency' | 'shop_url'>
>

export class ApiError extends Error {}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, init)
  if (!response.ok) throw new ApiError(await errorMessage(response))
  return (response.status === 204 ? undefined : await response.json()) as T
}

// FastAPI errors are {"detail": "text"} or {"detail": [{"loc": [...], "msg": "..."}]}.
async function errorMessage(response: Response): Promise<string> {
  try {
    const { detail } = await response.json()
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail.map((d) => `${d.loc?.at(-1) ?? 'field'}: ${d.msg}`).join('; ')
    }
  } catch {
    // not JSON
  }
  return `API returned ${response.status}`
}

export const getHealth = () => call<Health>('/health')

export function listItems(productType?: ProductType): Promise<Item[]> {
  const query = productType ? `?${new URLSearchParams({ product_type: productType })}` : ''
  return call<Item[]>(`/items${query}`)
}

export const updateItem = (id: number, changes: ItemChanges) =>
  call<Item>(`/items/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes),
  })

export const deleteItem = (id: number) => call<void>(`/items/${id}`, { method: 'DELETE' })

export const imageUrl = (id: number) => `${API_URL}/items/${id}/image`

// The API sends the file as a download (Content-Disposition: attachment).
export const exportUrl = `${API_URL}/items/export`
