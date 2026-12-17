import { useEffect, useState, type ReactNode } from 'react'
import { getBoard, listBoards, listItems, type Board, type Item, type ProductType } from './api'
import { SORTS, twoDigits, typeCounts, visibleItems, type Sort } from './catalogue'
import { ItemCard } from './ItemCard'

type Props = {
  boardId?: number // one board's items
  unsorted?: boolean // items not on any board
  onError: (err: Error) => void
}

// One board as a product catalogue: type pills, sort, search, product cards.
export function ItemsPage({ boardId, unsorted = false, onError }: Props) {
  const [board, setBoard] = useState<Board | null>(null)
  const [boards, setBoards] = useState<Board[]>([])
  const [items, setItems] = useState<Item[] | null>(null)
  const [type, setType] = useState<ProductType | ''>('')
  const [sort, setSort] = useState<Sort>('latest')
  const [search, setSearch] = useState('')

  useEffect(() => {
    let current = true
    Promise.all([
      listItems({ boardId, unsorted }),
      listBoards(), // for "move to board" in the edit form
      boardId === undefined ? Promise.resolve(null) : getBoard(boardId),
    ])
      .then(([list, all, one]) => {
        if (!current) return
        setItems(list)
        setBoards(all)
        setBoard(one)
      })
      .catch((err: Error) => current && onError(err))
    return () => { current = false }
  }, [boardId, unsorted, onError])

  // An item moved to another board leaves this page.
  const replace = (updated: Item) => setItems((list) => list
    ?.map((i) => (i.id === updated.id ? updated : i))
    .filter((i) => (unsorted ? i.board_id === null : i.board_id === boardId)) ?? null)
  const remove = (id: number) => setItems((list) => list?.filter((i) => i.id !== id) ?? null)

  const title = unsorted ? 'Not on a board' : board?.name ?? ''
  const types = items ? typeCounts(items) : []
  const shown = items ? visibleItems(items, type, search, sort) : []

  return (
    <section className="catalogue">
      <a href="#/" className="back">← All boards</a>
      <h1 className="catalogue-title">
        {title} {items && <span>({items.length})</span>}
      </h1>
      {board?.description && <p className="muted catalogue-description">{board.description}</p>}

      <div className="catalogue-tools">
        <div className="pills" role="group" aria-label="Product type">
          <Pill active={type === ''} onClick={() => setType('')}>
            All ({twoDigits(items?.length ?? 0)})
          </Pill>
          {types.map((t) => (
            <Pill key={t.type} active={type === t.type} onClick={() => setType(t.type)}>
              {t.type} ({twoDigits(t.count)})
            </Pill>
          ))}
        </div>
        <div className="catalogue-controls">
          <select aria-label="Sort" className="pill-control" value={sort}
            onChange={(e) => setSort(e.target.value as Sort)}>
            {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
          <input type="search" aria-label="Search" className="pill-control" placeholder="Search"
            value={search} onChange={(e) => setSearch(e.target.value)} maxLength={100} />
        </div>
      </div>

      {items === null && <p>Loading…</p>}
      {items?.length === 0 && (
        <p className="empty">
          Nothing here yet. Box an item in a reel, then save it from the shop's product page with the extension.
        </p>
      )}
      {items !== null && items.length > 0 && shown.length === 0 && (
        <p className="empty">No items match. Try another type or search.</p>
      )}
      <div className="product-grid">
        {shown.map((item, i) => (
          // The newest item gets the warm highlight, like the first tile of the design.
          <ItemCard key={item.id} item={item} boards={boards} onChanged={replace} onDeleted={remove}
            featured={i === 0 && sort === 'latest' && !type && !search} />
        ))}
      </div>
    </section>
  )
}

function Pill({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" className={`pill${active ? ' active' : ''}`} aria-pressed={active} onClick={onClick}>
      {children}
    </button>
  )
}
