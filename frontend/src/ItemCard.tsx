import { useState, type FormEvent } from 'react'
import { deleteItem, photoUrl, PRODUCT_TYPES, updateItem, type Board, type Item } from './api'
import { displayName, shopName, sourceName } from './catalogue'
import { formChanges, isHttpsUrl, toForm, type FormValues } from './itemForm'

type Props = {
  item: Item
  boards: Board[]
  featured?: boolean
  onChanged: (item: Item) => void
  onDeleted: (id: number) => void
}

export function ItemCard({ item, boards, featured = false, onChanged, onDeleted }: Props) {
  const [editing, setEditing] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [form, setForm] = useState<FormValues>(() => toForm(item))
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const name = displayName(item)
  const shop = shopName(item.shop_url)
  const source = sourceName(item)

  function startEdit() {
    setForm(toForm(item))
    setError(null)
    setMenuOpen(false)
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
    setMenuOpen(false)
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

  if (editing) {
    return (
      <article className="product-card editing" aria-label={name}>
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
          <label>
            Board
            <select {...field('board_id')}>
              <option value="">Not on a board</option>
              {boards.map((b) => <option key={b.id} value={String(b.id)}>{b.name}</option>)}
            </select>
          </label>
          {error && <p role="alert" className="error">{error}</p>}
          <div className="actions">
            <button type="submit" className="primary" disabled={busy}>Save</button>
            <button type="button" onClick={() => setEditing(false)} disabled={busy}>Cancel</button>
          </div>
        </form>
      </article>
    )
  }

  return (
    <article className={`product-card${featured ? ' featured' : ''}`} aria-label={name}>
      <div className="card-top">
        <span className="tag">{shop ?? item.product_type ?? 'Saved'}</span>
        <div className="card-menu">
          <button type="button" className="icon" aria-label={`More actions for ${name}`}
            aria-expanded={menuOpen} onClick={() => setMenuOpen(!menuOpen)} disabled={busy}>⋯</button>
          {menuOpen && (
            <div className="menu" role="menu">
              <button type="button" role="menuitem" onClick={startEdit}>Edit</button>
              <button type="button" role="menuitem" className="danger" onClick={remove}>Delete</button>
            </div>
          )}
        </div>
      </div>

      <div className="product-photo">
        {item.has_photo
          ? <img src={photoUrl(item.id)} alt="" loading="lazy" />
          : <div className="no-image" aria-hidden="true" />}
      </div>

      <div className="product-info">
        <div>
          <h2>{name}</h2>
          <p className="price">
            {item.price !== null ? `${item.currency ?? ''} ${item.price}`.trim() : 'No price yet'}
          </p>
          {source && isHttpsUrl(item.url) && (
            <a className="source" href={item.url} target="_blank" rel="noopener noreferrer">
              Seen on {source}
            </a>
          )}
        </div>
        {isHttpsUrl(item.shop_url) && (
          <a className="shop-pill" href={item.shop_url} target="_blank" rel="noopener noreferrer"
            aria-label="Shop">
            Shop <span className="arrow" aria-hidden="true">→</span>
          </a>
        )}
      </div>
      {error && <p role="alert" className="error card-error">{error}</p>}
    </article>
  )
}
