import { useEffect, useState } from 'react'

// Pages live in the URL's #part (#/, #/boards/3, #/unsorted), so the back button and
// bookmarks work, and the server needs no extra routes.
export type Route =
  | { page: 'boards' }
  | { page: 'board'; id: number }
  | { page: 'unsorted' }

export function parseRoute(hash: string): Route {
  const board = /^#\/boards\/(\d{1,9})$/.exec(hash)
  if (board) return { page: 'board', id: Number(board[1]) }
  if (hash === '#/unsorted') return { page: 'unsorted' }
  return { page: 'boards' }
}

export const boardHref = (id: number) => `#/boards/${id}`

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash))
  useEffect(() => {
    const update = () => {
      setRoute(parseRoute(window.location.hash))
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  return route
}
