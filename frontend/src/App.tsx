import { useCallback, useEffect, useState } from 'react'
import {
  exportUrl, listItems, logOut, me, NotSignedIn, PRODUCT_TYPES,
  type Account, type Item, type ProductType,
} from './api'
import { AuthPage } from './AuthPage'
import { ItemCard } from './ItemCard'

function App() {
  // undefined = still checking whether there's a session
  const [account, setAccount] = useState<Account | null | undefined>(undefined)
  const [authMessage, setAuthMessage] = useState<string | null>(null)
  // Stable, so the item list doesn't reload every time App re-renders.
  const signedOut = useCallback(() => setAccount(null), [])

  useEffect(() => {
    me()
      .then(setAccount)
      .catch((err: Error) => {
        if (!(err instanceof NotSignedIn)) setAuthMessage(`Can't reach Nookmark: ${err.message}`)
        setAccount(null)
      })
  }, [])

  if (account === undefined) return <main><p>Loading…</p></main>
  if (account === null) {
    return (
      <AuthPage message={authMessage}
        onSignedIn={(a) => { setAuthMessage(null); setAccount(a) }} />
    )
  }
  return <Items account={account} onSignedOut={signedOut} />
}

function Items({ account, onSignedOut }: { account: Account; onSignedOut: () => void }) {
  const [items, setItems] = useState<Item[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<ProductType | ''>('')

  useEffect(() => {
    let current = true
    listItems(filter || undefined)
      .then((list) => {
        if (!current) return // the filter changed while loading
        setItems(list)
        setError(null)
      })
      .catch((err: Error) => {
        if (!current) return
        if (err instanceof NotSignedIn) onSignedOut() // session ended or expired
        else setError(err.message)
      })
    return () => { current = false }
  }, [filter, onSignedOut])

  const replace = (updated: Item) =>
    setItems((list) => list?.map((i) => (i.id === updated.id ? updated : i)) ?? null)
  const remove = (id: number) => setItems((list) => list?.filter((i) => i.id !== id) ?? null)

  async function signOut() {
    try {
      await logOut() // ends the session on the server, not just in this browser
    } catch {
      // already signed out
    }
    onSignedOut()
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
          <a className="button" href={exportUrl}>Export to Excel</a>
          <span className="account">{account.email}</span>
          <button type="button" onClick={signOut}>Log out</button>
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

export default App
