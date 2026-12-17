import { useEffect, useState, type FormEvent } from 'react'
import { deleteItem, imageUrl, PRODUCT_TYPES, updateItem, type Item } from './api'
import { formChanges, isHttpsUrl, toForm, type FormValues } from './itemForm'

type Props = {
  item: Item
  onChanged: (item: Item) => void
  onDeleted: (id: number) => void
}

export function ItemCard({ item, onChanged, onDeleted }: Props) {
  const [editing, setEditing] = useState(false)
  const [form, setForm] = useState<FormValues>(() => toForm(item))
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const name = item.item_name || item.title || 'Untitled item'

  function startEdit() {
    setForm(toForm(item))
    setError(null)
    setEditing(true)
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    const result = formChanges(item, form)
    if ('error' in result) return setError(result.error)
    if (Object.keys(result.changes).length === 0) return setEditing(false)
    setBusy(true)
    try {
      onChanged(await updateItem(item.id, result.changes))
      setEditing(false)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (!window.confirm(`Delete "${name}"?`)) return
    setBusy(true)
    try {
      await deleteItem(item.id)
      onDeleted(item.id)
    } catch (err) {
      setError((err as Error).message)
      setBusy(false)
    }
  }

  const field = (key: keyof FormValues) => ({
    value: form[key],
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value }),
  })

  return (
    <article className="card" aria-label={name}>
      <Picture item={item} />
      <div className="card-body">
        {editing ? (
          <form onSubmit={save} className="edit">
            <label>Name<input {...field('item_name')} maxLength={200} /></label>
            <label>
              Type
              <select {...field('product_type')}>
                <option value="">—</option>
                {PRODUCT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </label>
            <label>Brand<input {...field('brand')} maxLength={60} /></label>
            <div className="row">
              <label>Price<input {...field('price')} inputMode="decimal" placeholder="14.90" /></label>
              <label>Currency<input {...field('currency')} maxLength={3} placeholder="SGD" /></label>
            </div>
            <label>Shop link<input {...field('shop_url')} type="url" placeholder="https://" /></label>
            {error && <p role="alert" className="error">{error}</p>}
            <div className="actions">
              <button type="submit" disabled={busy}>Save</button>
              <button type="button" onClick={() => setEditing(false)} disabled={busy}>Cancel</button>
            </div>
          </form>
        ) : (
          <>
            <h2>{name}</h2>
            <p className="meta">
              {[item.product_type, item.brand, item.colour, item.material].filter(Boolean).join(' · ')}
            </p>
            <p className="price">
              {item.price !== null ? `${item.currency ?? ''} ${item.price}`.trim() : 'No price yet'}
            </p>
            <p className="links">
              {isHttpsUrl(item.shop_url) && (
                <a href={item.shop_url} target="_blank" rel="noopener noreferrer">Shop</a>
              )}
              {isHttpsUrl(item.url) && (
                <a href={item.url} target="_blank" rel="noopener noreferrer">Source</a>
              )}
            </p>
            {error && <p role="alert" className="error">{error}</p>}
            <div className="actions">
              <button type="button" onClick={startEdit} disabled={busy}>Edit</button>
              <button type="button" onClick={remove} disabled={busy} className="danger">Delete</button>
            </div>
          </>
        )}
      </div>
    </article>
  )
}

function Picture({ item }: { item: Item }) {
  if (item.has_image) return <Screenshot id={item.id} />
  if (isHttpsUrl(item.thumbnail_url)) {
    return <img src={item.thumbnail_url} alt="" loading="lazy" referrerPolicy="no-referrer" />
  }
  return <div className="no-image" aria-hidden="true" />
}

// Our own screenshot: fetched with the token, shown from a local copy, freed when the card goes.
function Screenshot({ id }: { id: number }) {
  const [src, setSrc] = useState<string | null>(null)
  useEffect(() => {
    let url: string | null = null
    let current = true
    imageUrl(id)
      .then((u) => {
        url = u
        if (current) setSrc(u)
        else URL.revokeObjectURL(u)
      })
      .catch(() => {}) // no picture is fine; the card still works
    return () => {
      current = false
      if (url) URL.revokeObjectURL(url)
    }
  }, [id])
  return src ? <img src={src} alt="" /> : <div className="no-image" aria-hidden="true" />
}
