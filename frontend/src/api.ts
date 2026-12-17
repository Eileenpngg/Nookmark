// All calls to the backend go through here. The frontend holds no business logic.
const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8100'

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
// The token is missing or the API didn't accept it: ask for it again.
export class NotSignedIn extends ApiError {}

// The access token from `python -m app.users create`. Kept in localStorage so it survives a
// reload. Any script on this page could read it, which is why the page loads no third-party
// scripts and React escapes everything it shows.
const TOKEN_KEY = 'nookmark-token'
export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const setToken = (token: string) => localStorage.setItem(TOKEN_KEY, token.trim())
export const clearToken = () => localStorage.removeItem(TOKEN_KEY)

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const token = getToken()
  if (!token) throw new NotSignedIn('Paste your access token to continue')
  const headers = new Headers(init.headers)
  headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(`${API_URL}${path}`, { ...init, headers })
  if (response.status === 401) throw new NotSignedIn('That access token was not accepted')
  if (!response.ok) throw new ApiError(await errorMessage(response))
  return response
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await send(path, init)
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

// Images and the Excel file need the token too, which <img src> and <a href> can't send.
// So they are fetched here and handed back as a local blob: URL.
export async function imageUrl(id: number): Promise<string> {
  return URL.createObjectURL(await (await send(`/items/${id}/image`)).blob())
}

export async function downloadExport(): Promise<void> {
  const response = await send('/items/export')
  const name = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')?.[1]
  const url = URL.createObjectURL(await response.blob())
  const link = Object.assign(document.createElement('a'), { href: url, download: name ?? 'nookmark.xlsx' })
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 10_000) // after the browser has saved it
}
