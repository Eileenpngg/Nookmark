import { useCallback, useEffect, useState } from 'react'
import { exportUrl, logOut, me, NotSignedIn, type Account } from './api'
import { AuthPage } from './AuthPage'
import { BoardsPage } from './BoardsPage'
import { ItemsPage } from './ItemsPage'
import { useRoute } from './route'

function App() {
  // undefined = still checking whether there's a session
  const [account, setAccount] = useState<Account | null | undefined>(undefined)
  const [authMessage, setAuthMessage] = useState<string | null>(null)
  // Stable, so pages don't reload every time App re-renders.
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
  return <Shell account={account} onSignedOut={signedOut} />
}

function Shell({ account, onSignedOut }: { account: Account; onSignedOut: () => void }) {
  const route = useRoute()
  const page = window.location.hash
  // An error belongs to the page it happened on, so it's gone after you move on.
  const [error, setError] = useState<{ message: string; page: string } | null>(null)

  // Every page sends its errors here: an ended session goes back to the log-in page.
  const onError = useCallback((err: Error) => {
    if (err instanceof NotSignedIn) onSignedOut()
    else setError({ message: err.message, page: window.location.hash })
  }, [onSignedOut])

  async function signOut() {
    try {
      await logOut() // ends the session on the server, not just in this browser
    } catch {
      // already signed out
    }
    onSignedOut()
  }

  return (
    <>
      <header className="topbar">
        <a href="#/" className="wordmark">nookmark</a>
        <nav>
          <a href="#/">Boards</a>
          <a href={exportUrl}>Export to Excel</a>
          <span className="account">{account.email}</span>
          <button type="button" onClick={signOut}>Log out</button>
        </nav>
      </header>
      <main>
        {error?.page === page && <p role="alert" className="error">Something went wrong: {error.message}</p>}
        {route.page === 'boards' && <BoardsPage onError={onError} />}
        {route.page === 'board' && <ItemsPage key={route.id} boardId={route.id} onError={onError} />}
        {route.page === 'unsorted' && <ItemsPage key="unsorted" unsorted onError={onError} />}
      </main>
    </>
  )
}

export default App
