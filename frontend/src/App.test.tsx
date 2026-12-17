import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type { Board, Item } from './api'
import { basket, dreamHome, kitchen, lamp } from './testData'

// A fake backend: answers the calls the web app makes, and records them.
// `signedIn` stands for the session cookie the real API would set.
const PASSWORD = 'correct horse battery'
let items: Item[]
let boards: Board[]
let signedIn: boolean
let calls: { method: string; path: string; body?: unknown; credentials?: string }[]

function json(data: unknown, status = 200) {
  return new Response(status === 204 ? null : JSON.stringify(data), {
    status, headers: { 'Content-Type': 'application/json' },
  })
}

beforeEach(() => {
  items = [lamp, basket]
  boards = [dreamHome, kitchen]
  signedIn = true
  window.location.hash = '#/boards/1' // most tests are about one board's items
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const { pathname, searchParams } = new URL(url)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method, path: pathname + (searchParams.size ? `?${searchParams}` : ''), body,
      credentials: init?.credentials })

    if (pathname === '/auth/login') {
      if (body.password !== PASSWORD) return json({ detail: 'Wrong email or password' }, 401)
      signedIn = true
      return json({ email: body.email })
    }
    if (pathname === '/auth/signup') {
      signedIn = true
      return json({ email: body.email }, 201)
    }
    if (!signedIn) return json({ detail: 'Please log in' }, 401)
    if (pathname === '/auth/me') return json({ email: 'eileen@example.com' })
    if (pathname === '/auth/logout') {
      signedIn = false
      return json(null, 204)
    }

    const id = Number(pathname.split('/')[2])
    if (pathname === '/boards' && method === 'GET') return json(boards)
    if (pathname === '/boards' && method === 'POST') {
      const board = { ...kitchen, id: 9, name: body.name, description: body.description, item_count: 0, cover_item_ids: [] }
      boards = [board, ...boards]
      return json(board, 201)
    }
    if (pathname.startsWith('/boards/')) return json(boards.find((b) => b.id === id))
    if (method === 'GET') {
      const type = searchParams.get('product_type')
      const board = searchParams.get('board_id')
      return json(items.filter((i) =>
        (!type || i.product_type === type)
        && (!board || i.board_id === Number(board))
        && (!searchParams.has('unsorted') || i.board_id === null)))
    }
    if (method === 'PATCH') {
      if (body.currency === 'XXX') {
        return json({ detail: [{ loc: ['body', 'currency'], msg: 'Unknown currency' }] }, 422)
      }
      return json({ ...items.find((i) => i.id === id)!, ...body })
    }
    if (method === 'DELETE') return json(null, 204)
    return json({ detail: 'Not found' }, 404)
  }))
})

afterEach(() => {
  window.location.hash = ''
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const card = (name: string) => screen.getByRole('article', { name })

async function fillLogin(email: string, password: string) {
  await userEvent.type(await screen.findByLabelText('Email'), email)
  await userEvent.type(screen.getByLabelText('Password'), password)
}

describe('logging in', () => {
  it('shows the log-in page when there is no session', async () => {
    signedIn = false
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Login' })).toBeTruthy()
    expect((screen.getByLabelText('Remember me') as HTMLInputElement).checked).toBe(true)
    expect(screen.queryByRole('article')).toBeNull()
  })

  it('logs in and shows your items', async () => {
    signedIn = false
    render(<App />)
    await fillLogin('eileen@example.com', PASSWORD)
    await userEvent.click(screen.getByLabelText('Remember me')) // untick
    await userEvent.click(screen.getByRole('button', { name: 'Log in' }))

    await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    const loginCall = calls.find((c) => c.path === '/auth/login')
    expect(loginCall?.body).toEqual({ email: 'eileen@example.com', password: PASSWORD, remember: false })
    expect(calls.every((c) => c.credentials === 'include')).toBe(true) // the cookie is sent
  })

  it('shows the error for a wrong password', async () => {
    signedIn = false
    render(<App />)
    await fillLogin('eileen@example.com', 'wrong password')
    await userEvent.click(screen.getByRole('button', { name: 'Log in' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Wrong email or password')
  })

  it('creates an account', async () => {
    signedIn = false
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: 'Create an account' }))
    expect(screen.getByRole('heading', { name: 'Create account' })).toBeTruthy()
    await fillLogin('new@example.com', 'a long enough password')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))

    await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    expect(calls.find((c) => c.path === '/auth/signup')?.body)
      .toEqual({ email: 'new@example.com', password: 'a long enough password', remember: true })
  })

  it('checks the password length before signing up', async () => {
    signedIn = false
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: 'Create an account' }))
    await fillLogin('new@example.com', 'short')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(screen.getByRole('alert').textContent).toBe('Password must be at least 8 characters')
    expect(calls.some((c) => c.path === '/auth/signup')).toBe(false)
  })

  it('explains how to reset a forgotten password', async () => {
    signedIn = false
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: 'Forgot password?' }))
    expect(screen.getByText(/reset-password/)).toBeTruthy()
  })

  it('logs out on the server', async () => {
    render(<App />)
    await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    expect(screen.getByText('eileen@example.com')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Log out' }))

    expect(await screen.findByRole('heading', { name: 'Login' })).toBeTruthy()
    expect(calls.at(-1)).toMatchObject({ method: 'POST', path: '/auth/logout' })
  })

  it('goes back to the log-in page when the session ends', async () => {
    render(<App />)
    await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    signedIn = false // e.g. expired, or logged out in another tab
    await userEvent.selectOptions(screen.getByLabelText('Type'), 'storage')
    expect(await screen.findByRole('heading', { name: 'Login' })).toBeTruthy()
  })

  it("says so when the API can't be reached", async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch') }))
    render(<App />)
    expect((await screen.findByRole('alert')).textContent).toContain("Can't reach Nookmark")
  })
})

describe('item list', () => {
  it('shows saved items with price and shop link', async () => {
    render(<App />)
    const lampCard = await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    expect(within(lampCard).getByText('SGD 79.00')).toBeTruthy()
    expect(within(lampCard).getByRole('link', { name: 'Shop' }).getAttribute('href'))
      .toBe('https://www.ikea.com/sg/en/p/lamp-1/')
    expect(within(card('Seagrass Basket')).getByText('No price yet')).toBeTruthy()
  })

  it('never renders a non-https shop link', async () => {
    items = [{ ...lamp, shop_url: 'javascript:alert(1)' }]
    render(<App />)
    const lampCard = await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    expect(within(lampCard).queryByRole('link', { name: 'Shop' })).toBeNull()
  })

  it('filters by product type', async () => {
    render(<App />)
    await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    await userEvent.selectOptions(screen.getByLabelText('Type'), 'storage')
    await screen.findByText('Seagrass Basket')
    expect(screen.queryByText('Rattan Floor Lamp')).toBeNull()
    expect(calls.at(-1)?.path).toBe('/items?product_type=storage&board_id=1')
  })

  it('links to the Excel export and the pictures (the cookie goes with them)', async () => {
    render(<App />)
    const basketCard = await screen.findByRole('article', { name: 'Seagrass Basket' })
    expect(screen.getByRole('link', { name: 'Export to Excel' }).getAttribute('href'))
      .toBe('http://localhost:8100/items/export')
    expect(basketCard.querySelector('img')?.getAttribute('src')).toBe('http://localhost:8100/items/1/picture')
  })

  it('says so when there are no items', async () => {
    items = []
    render(<App />)
    expect(await screen.findByText(/Nothing here yet/)).toBeTruthy()
  })
})

describe('editing', () => {
  it('saves only the changed fields', async () => {
    render(<App />)
    const basketCard = await screen.findByRole('article', { name: 'Seagrass Basket' })
    await userEvent.click(within(basketCard).getByRole('button', { name: 'Edit' }))
    await userEvent.type(within(basketCard).getByLabelText('Price'), '14.9')
    await userEvent.click(within(basketCard).getByRole('button', { name: 'Save' }))

    expect(calls.at(-1)).toMatchObject({ method: 'PATCH', path: '/items/1', body: { price: '14.90' } })
    expect(await within(card('Seagrass Basket')).findByText('SGD 14.90')).toBeTruthy()
  })

  it('shows the check message and sends nothing for a bad price', async () => {
    render(<App />)
    const basketCard = await screen.findByRole('article', { name: 'Seagrass Basket' })
    await userEvent.click(within(basketCard).getByRole('button', { name: 'Edit' }))
    await userEvent.type(within(basketCard).getByLabelText('Price'), 'cheap')
    await userEvent.click(within(basketCard).getByRole('button', { name: 'Save' }))

    expect(within(basketCard).getByRole('alert').textContent).toContain('Price must be a number')
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('shows the API error when the server rejects a change', async () => {
    render(<App />)
    const basketCard = await screen.findByRole('article', { name: 'Seagrass Basket' })
    await userEvent.click(within(basketCard).getByRole('button', { name: 'Edit' }))
    const currency = within(basketCard).getByLabelText('Currency')
    await userEvent.clear(currency)
    await userEvent.type(currency, 'XXX')
    await userEvent.click(within(basketCard).getByRole('button', { name: 'Save' }))

    expect((await within(basketCard).findByRole('alert')).textContent).toBe('currency: Unknown currency')
  })
})

describe('deleting', () => {
  it('deletes after the user confirms', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<App />)
    const basketCard = await screen.findByRole('article', { name: 'Seagrass Basket' })
    await userEvent.click(within(basketCard).getByRole('button', { name: 'Delete' }))

    expect(calls.at(-1)).toMatchObject({ method: 'DELETE', path: '/items/1' })
    expect(screen.queryByRole('article', { name: 'Seagrass Basket' })).toBeNull()
  })

  it('keeps the item when the user cancels', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    render(<App />)
    const basketCard = await screen.findByRole('article', { name: 'Seagrass Basket' })
    await userEvent.click(within(basketCard).getByRole('button', { name: 'Delete' }))

    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
    expect(card('Seagrass Basket')).toBeTruthy()
  })
})

describe('boards', () => {
  beforeEach(() => { window.location.hash = '' })

  it('shows your boards with cover, item count and last update', async () => {
    render(<App />)
    const card = await screen.findByRole('link', { name: 'My Dream Home' })
    expect(within(card).getByText('Warm and calm')).toBeTruthy()
    expect(within(card).getByText(/^2 items · Updated /)).toBeTruthy()
    expect([...card.querySelectorAll('img')].map((i) => i.getAttribute('src'))).toEqual([
      'http://localhost:8100/items/2/picture', 'http://localhost:8100/items/1/picture',
    ])
    expect(card.getAttribute('href')).toBe('#/boards/1')
    expect(within(screen.getByRole('link', { name: 'Kitchen Renovation' })).getByText(/^0 items/)).toBeTruthy()
  })

  it("opens a board's items", async () => {
    render(<App />)
    await userEvent.click(await screen.findByRole('link', { name: 'My Dream Home' }))
    expect(await screen.findByRole('heading', { name: 'My Dream Home' })).toBeTruthy()
    expect(await screen.findByRole('article', { name: 'Rattan Floor Lamp' })).toBeTruthy()
  })

  it('creates a board', async () => {
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: 'New board' }))
    await userEvent.type(screen.getByLabelText('Board name'), 'Bedroom Inspiration')
    await userEvent.type(screen.getByLabelText('Description (optional)'), 'Soft linen')
    await userEvent.click(screen.getByRole('button', { name: 'Create board' }))

    expect(await screen.findByRole('link', { name: 'Bedroom Inspiration' })).toBeTruthy()
    expect(calls.find((c) => c.method === 'POST' && c.path === '/boards')?.body)
      .toEqual({ name: 'Bedroom Inspiration', description: 'Soft linen' })
  })

  it('needs a board name', async () => {
    render(<App />)
    await userEvent.click(await screen.findByRole('button', { name: 'New board' }))
    await userEvent.click(screen.getByRole('button', { name: 'Create board' }))
    expect(screen.getByRole('alert').textContent).toBe('Give the board a name')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows items that are not on a board', async () => {
    items = [lamp, { ...basket, board_id: null }]
    render(<App />)
    await userEvent.click(await screen.findByRole('link', { name: /Not on a board/ }))
    expect(await screen.findByRole('article', { name: 'Seagrass Basket' })).toBeTruthy()
    expect(screen.queryByRole('article', { name: 'Rattan Floor Lamp' })).toBeNull()
  })
})
