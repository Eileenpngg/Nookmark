import { useEffect, useState, type FormEvent } from 'react'
import {
  clearToken, downloadExport, getToken, listItems, NotSignedIn, PRODUCT_TYPES, setToken,
  type Item, type ProductType,
} from './api'
import { ItemCard } from './ItemCard'

function App() {
  const [signedIn, setSignedIn] = useState(() => getToken() !== null)
  const [signInMessage, setSignInMessage] = useState<string | null>(null)
  const [items, setItems] = useState<Item[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<ProductType | ''>('')

  // Any call that comes back 401 lands here: forget the token and ask again.
  function handleError(err: Error) {
    if (err instanceof NotSignedIn) {
      clearToken()
      setSignedIn(false)
      setSignInMessage(err.message)
    } else {
      setError(err.message)
    }
  }

  useEffect(() => {
    if (!signedIn) return
    let current = true
    listItems(filter || undefined)
      .then((list) => {
        if (!current) return // the filter changed while loading
        setItems(list)
        setError(null)
      })
      .catch((err: Error) => {
        if (current) handleError(err)
      })
    return () => { current = false }
  }, [filter, signedIn])

  if (!signedIn) {
    return (
      <main>
        <header><h1>Nookmark</h1></header>
        <SignIn message={signInMessage} onDone={() => { setItems(null); setSignedIn(true) }} />
      </main>
    )
  }

  const replace = (updated: Item) =>
    setItems((list) => list?.map((i) => (i.id === updated.id ? updated : i)) ?? null)
  const remove = (id: number) => setItems((list) => list?.filter((i) => i.id !== id) ?? null)
  const signOut = () => {
    clearToken()
    setSignInMessage(null)
    setSignedIn(false)
  }

  return (
    <main>
      <header>
        <h1>Nookmark</h1>
        <div className="toolbar">
          <div className="filter">
            <label htmlFor="type-filter">Type</label>
            <select id="type-filter" value={filter}
              onChange={(e) => setFilter(e.target.value as ProductType | '')}>
              <option value="">All</option>
              {PRODUCT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </div>
          {/* Always exports every item, whatever the filter shows. */}
          <button type="button" className="button" onClick={() => downloadExport().catch(handleError)}>
            Export to Excel
          </button>
          <button type="button" onClick={signOut}>Sign out</button>
        </div>
      </header>

      {error && <p role="alert" className="error">Couldn't load items: {error}</p>}
      {!error && items === null && <p>Loading…</p>}
      {items?.length === 0 && (
        <p className="empty">
          {filter ? `No ${filter} items.` : 'No items yet. Use the Chrome extension to save one from a reel.'}
        </p>
      )}
      <section className="grid">
        {items?.map((item) => (
          <ItemCard key={item.id} item={item} onChanged={replace} onDeleted={remove} />
        ))}
      </section>
    </main>
  )
}

function SignIn({ message, onDone }: { message: string | null; onDone: () => void }) {
  const [token, setValue] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!token.trim()) return
    setToken(token)
    onDone()
  }

  return (
    <form className="sign-in" onSubmit={submit}>
      {message && <p role="alert" className="error">{message}</p>}
      <label htmlFor="token">Access token</label>
      <input id="token" type="password" autoComplete="off" value={token}
        onChange={(e) => setValue(e.target.value)} placeholder="nm_…" />
      <p className="hint">
        Get one with <code>docker compose exec backend python -m app.users create your-name</code>
      </p>
      <button type="submit">Sign in</button>
    </form>
  )
}

export default App
