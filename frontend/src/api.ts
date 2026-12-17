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
  has_image: boolean // our screenshot (private)
  has_photo: boolean // the shop's product photo
  board_id: number | null
  created_at: string
}

export type Board = {
  id: number
  name: string
  description: string | null
  item_count: number
  cover_item_ids: number[] // up to 4, newest first
  created_at: string
  updated_at: string
}

// The fields the API lets you change (PATCH /items/{id}). null clears a field.
export type ItemChanges = Partial<
  Pick<Item, 'title' | 'item_name' | 'product_type' | 'brand' | 'price' | 'currency' | 'shop_url' | 'board_id'>
>

export class ApiError extends Error {}
// No session, or it ended: show the log-in page.
export class NotSignedIn extends ApiError {}

// The session is an HttpOnly cookie set by the API at log-in: this code never sees it, and
// neither could any script that got into the page. credentials: 'include' makes the browser
// send it to the API (a different port, so a different origin).
async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { ...init, credentials: 'include' })
  if (response.status === 401 && !path.startsWith('/auth/login')) {
    throw new NotSignedIn('Please log in')
  }
  if (!response.ok) throw new ApiError(await errorMessage(response))
  return (response.status === 204 ? undefined : await response.json()) as T
}

const postJson = <T>(path: string, body: unknown) =>
  call<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

export type Account = { email: string }

export const me = () => call<Account>('/auth/me')
export const logIn = (email: string, password: string, remember: boolean) =>
  postJson<Account>('/auth/login', { email, password, remember })
export const signUp = (email: string, password: string, remember: boolean) =>
  postJson<Account>('/auth/signup', { email, password, remember })
export const logOut = () => call<void>('/auth/logout', { method: 'POST' })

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

export type ItemFilter = { productType?: ProductType; boardId?: number; unsorted?: boolean }

export function listItems({ productType, boardId, unsorted }: ItemFilter = {}): Promise<Item[]> {
  const params = new URLSearchParams()
  if (productType) params.set('product_type', productType)
  if (boardId !== undefined) params.set('board_id', String(boardId))
  if (unsorted) params.set('unsorted', 'true')
  return call<Item[]>(`/items${params.size ? `?${params}` : ''}`)
}

export const listBoards = () => call<Board[]>('/boards')
export const getBoard = (id: number) => call<Board>(`/boards/${id}`)
export const createBoard = (name: string, description: string) =>
  postJson<Board>('/boards', { name, description: description || null })
export const updateBoard = (id: number, changes: { name?: string; description?: string }) =>
  call<Board>(`/boards/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes),
  })
export const deleteBoard = (id: number) => call<void>(`/boards/${id}`, { method: 'DELETE' })

export const updateItem = (id: number, changes: ItemChanges) =>
  call<Item>(`/items/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(changes),
  })

export const deleteItem = (id: number) => call<void>(`/items/${id}`, { method: 'DELETE' })

// Plain links: the browser sends the session cookie with them.
// The shop's product photo. (The screenshot is never shown: it's only what the item was
// identified from.)
export const photoUrl = (id: number) => `${API_URL}/items/${id}/photo`

// The API sends the file as a download (Content-Disposition: attachment).
export const exportUrl = `${API_URL}/items/export`
