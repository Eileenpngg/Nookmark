import { useEffect, useState } from 'react'
import { getBoard, listItems, PRODUCT_TYPES, type Board, type Item, type ProductType } from './api'
import { ItemCard } from './ItemCard'

type Props = {
  boardId?: number // one board's items
  unsorted?: boolean // items not on any board
  onError: (err: Error) => void
}

export function ItemsPage({ boardId, unsorted = false, onError }: Props) {
  const [board, setBoard] = useState<Board | null>(null)
  const [items, setItems] = useState<Item[] | null>(null)
  const [filter, setFilter] = useState<ProductType | ''>('')

  useEffect(() => {
    if (boardId === undefined) return
    let current = true
    getBoard(boardId)
      .then((b) => current && setBoard(b))
      .catch((err: Error) => current && onError(err))
    return () => { current = false }
  }, [boardId, onError])

  useEffect(() => {
    let current = true
    listItems({ boardId, unsorted, productType: filter || undefined })
      .then((list) => current && setItems(list)) // ignore if the filter changed while loading
      .catch((err: Error) => current && onError(err))
    return () => { current = false }
  }, [boardId, unsorted, filter, onError])

  const replace = (updated: Item) =>
    setItems((list) => list?.map((i) => (i.id === updated.id ? updated : i)) ?? null)
  const remove = (id: number) => setItems((list) => list?.filter((i) => i.id !== id) ?? null)

  const title = unsorted ? 'Not on a board' : board?.name ?? ''

  return (
    <section>
      <a href="#/" className="back">← All boards</a>
      <div className="page-head">
        <div>
          <h1>{title}</h1>
          {board?.description && <p className="muted">{board.description}</p>}
        </div>
        <div className="filter">
          <label htmlFor="type-filter">Type</label>
          <select id="type-filter" value={filter}
            onChange={(e) => setFilter(e.target.value as ProductType | '')}>
            <option value="">All</option>
            {PRODUCT_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        </div>
      </div>

      {items === null && <p>Loading…</p>}
      {items?.length === 0 && (
        <p className="empty">
          {filter ? `No ${filter} items here.` : 'Nothing here yet. Save an item from a reel with the Chrome extension.'}
        </p>
      )}
      <div className="grid">
        {items?.map((item) => (
          <ItemCard key={item.id} item={item} onChanged={replace} onDeleted={remove} />
        ))}
      </div>
    </section>
  )
}
