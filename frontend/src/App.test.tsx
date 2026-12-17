import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type { Item } from './api'
import { basket, lamp } from './testData'

// A fake backend: answers the calls the web app makes, and records them.
const TOKEN = 'nm_test-token'
let items: Item[]
let calls: { method: string; path: string; body?: unknown; auth: string | null }[]

function json(data: unknown, status = 200) {
  return new Response(status === 204 ? null : JSON.stringify(data), {
    status, headers: { 'Content-Type': 'application/json' },
  })
}

beforeEach(() => {
  items = [lamp, basket]
  calls = []
  localStorage.setItem('nookmark-token', TOKEN)
  // jsdom has no blob: URLs.
  URL.createObjectURL = vi.fn(() => 'blob:fake')
  URL.revokeObjectURL = vi.fn()
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const { pathname, searchParams } = new URL(url)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    const auth = new Headers(init?.headers).get('Authorization')
    calls.push({ method, path: pathname + (searchParams.size ? `?${searchParams}` : ''), body, auth })
    if (auth !== `Bearer ${TOKEN}`) return json({ detail: 'Missing or invalid access token' }, 401)
    const id = Number(pathname.split('/')[2])
    // Plain text bodies: jsdom's Blob can't be put in Node's Response.
    if (pathname.endsWith('/image')) return new Response('jpeg')
    if (pathname === '/items/export') {
      return new Response('xlsx', {
        headers: { 'Content-Disposition': 'attachment; filename="nookmark-2026-12-17.xlsx"' },
      })
    }
    if (method === 'GET') {
      const type = searchParams.get('product_type')
      return json(type ? items.filter((i) => i.product_type === type) : items)
    }
    if (method === 'PATCH') {
      if (body.currency === 'XXX') {
        return json({ detail: [{ loc: ['body', 'currency'], msg: 'Unknown currency' }] }, 422)
      }
      const updated = { ...items.find((i) => i.id === id)!, ...body }
      return json(updated)
    }
    if (method === 'DELETE') return json(null, 204)
    return json({ detail: 'Not found' }, 404)
  }))
})

afterEach(() => {
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const card = (name: string) => screen.getByRole('article', { name })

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
    expect(calls.at(-1)?.path).toBe('/items?product_type=storage')
  })

  it('downloads the Excel export with the token', async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    render(<App />)
    await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    await userEvent.click(screen.getByRole('button', { name: 'Export to Excel' }))

    expect(calls.at(-1)).toMatchObject({ path: '/items/export', auth: `Bearer ${TOKEN}` })
    const link = click.mock.contexts[0] as HTMLAnchorElement
    expect(link.download).toBe('nookmark-2026-12-17.xlsx')
    expect(link.href).toBe('blob:fake')
  })

  it('loads screenshots with the token', async () => {
    render(<App />)
    const basketCard = await screen.findByRole('article', { name: 'Seagrass Basket' })
    await waitFor(() => expect(basketCard.querySelector('img')?.getAttribute('src')).toBe('blob:fake'))
    expect(calls.find((c) => c.path === '/items/1/image')?.auth).toBe(`Bearer ${TOKEN}`)
  })

  it('says so when there are no items', async () => {
    items = []
    render(<App />)
    expect(await screen.findByText(/No items yet/)).toBeTruthy()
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

describe('signing in', () => {
  it('asks for a token and calls nothing without one', async () => {
    localStorage.clear()
    render(<App />)
    expect(screen.getByLabelText('Access token')).toBeTruthy()
    expect(calls).toEqual([])
  })

  it('sends the pasted token with every call', async () => {
    localStorage.clear()
    render(<App />)
    await userEvent.type(screen.getByLabelText('Access token'), `  ${TOKEN} `)
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    expect(calls[0]).toMatchObject({ path: '/items', auth: `Bearer ${TOKEN}` })
    expect(localStorage.getItem('nookmark-token')).toBe(TOKEN) // spaces trimmed
  })

  it('asks again when the token is rejected, and forgets it', async () => {
    localStorage.setItem('nookmark-token', 'nm_revoked')
    render(<App />)
    expect((await screen.findByRole('alert')).textContent).toBe('That access token was not accepted')
    expect(screen.getByLabelText('Access token')).toBeTruthy()
    expect(localStorage.getItem('nookmark-token')).toBeNull()
  })

  it('signs out', async () => {
    render(<App />)
    await screen.findByRole('article', { name: 'Rattan Floor Lamp' })
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(screen.getByLabelText('Access token')).toBeTruthy()
    expect(localStorage.getItem('nookmark-token')).toBeNull()
  })
})
