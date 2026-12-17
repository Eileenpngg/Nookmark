import { useEffect, useState, type FormEvent } from 'react'
import { createBoard, listBoards, listItems, NotSignedIn, pictureUrl, type Board } from './api'
import { itemCount, timeAgo } from './format'
import { boardHref } from './route'

type Props = { onError: (err: Error) => void }

export function BoardsPage({ onError }: Props) {
  const [boards, setBoards] = useState<Board[] | null>(null)
  const [unsorted, setUnsorted] = useState(0)
  const [creating, setCreating] = useState(false)

  useEffect(() => {
    let current = true
    Promise.all([listBoards(), listItems({ unsorted: true })])
      .then(([list, loose]) => {
        if (!current) return
        setBoards(list)
        setUnsorted(loose.length)
      })
      .catch((err: Error) => current && onError(err))
    return () => { current = false }
  }, [onError])

  return (
    <section className="boards-page">
      <div className="page-head">
        <div>
          <h1>Your boards</h1>
          {boards && <p className="muted">{boards.length} {boards.length === 1 ? 'board' : 'boards'}</p>}
        </div>
        {!creating && (
          <button type="button" className="primary" onClick={() => setCreating(true)}>New board</button>
        )}
      </div>

      {creating && (
        <NewBoard onCancel={() => setCreating(false)} onError={onError}
          onCreated={(board) => { setBoards((list) => [board, ...(list ?? [])]); setCreating(false) }} />
      )}

      {boards === null && <p>Loading…</p>}
      {boards?.length === 0 && !creating && (
        <p className="empty">No boards yet. Create one, like “My Dream Home” or “Kitchen Renovation”.</p>
      )}

      <div className="board-grid">
        {boards?.map((board, i) => (
          // The most recently updated board is shown bigger, like the first tile of a mood board.
          <BoardCard key={board.id} board={board} featured={i === 0 && boards.length > 2} />
        ))}
        {unsorted > 0 && (
          <a className="board-card unsorted" href="#/unsorted">
            <div className="board-info">
              <h2>Not on a board</h2>
              <p className="muted">{itemCount(unsorted)} saved before boards, or without one</p>
            </div>
          </a>
        )}
      </div>
    </section>
  )
}

function BoardCard({ board, featured }: { board: Board; featured: boolean }) {
  const covers = board.cover_item_ids
  return (
    <a className={`board-card${featured ? ' featured' : ''}`} href={boardHref(board.id)}
      aria-label={board.name}>
      <div className={`cover cover-${Math.min(covers.length, 4)}`} aria-hidden="true">
        {covers.map((id) => <img key={id} src={pictureUrl(id)} alt="" loading="lazy" />)}
      </div>
      <div className="board-info">
        <h2>{board.name}</h2>
        {board.description && <p className="description">{board.description}</p>}
        <p className="muted">{itemCount(board.item_count)} · Updated {timeAgo(board.updated_at)}</p>
      </div>
    </a>
  )
}

type NewBoardProps = {
  onCreated: (board: Board) => void
  onCancel: () => void
  onError: (err: Error) => void
}

function NewBoard({ onCreated, onCancel, onError }: NewBoardProps) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [message, setMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!name.trim()) return setMessage('Give the board a name')
    setBusy(true)
    try {
      onCreated(await createBoard(name.trim(), description.trim()))
    } catch (err) {
      setBusy(false)
      if (err instanceof NotSignedIn) return onError(err)
      setMessage((err as Error).message)
    }
  }

  return (
    <form className="new-board" onSubmit={submit}>
      <label htmlFor="board-name">Board name</label>
      <input id="board-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={80}
        placeholder="e.g. My Dream Home" autoFocus />
      <label htmlFor="board-description">Description (optional)</label>
      <input id="board-description" value={description} maxLength={300}
        onChange={(e) => setDescription(e.target.value)} placeholder="What's this board for?" />
      {message && <p role="alert" className="error">{message}</p>}
      <div className="actions">
        <button type="submit" className="primary" disabled={busy}>Create board</button>
        <button type="button" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </form>
  )
}
