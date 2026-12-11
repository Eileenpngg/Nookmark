import { useEffect, useState } from 'react'
import { getHealth, type Health } from './api'

function App() {
  const [health, setHealth] = useState<Health | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getHealth()
      .then(setHealth)
      .catch((err: Error) => setError(err.message))
  }, [])

  return (
    <main>
      <h1>Nookmark</h1>
      <p>Save dream-home reels, sort them, export to Excel.</p>
      {error && <p role="alert">API unreachable: {error}</p>}
      {!error && !health && <p>Checking API…</p>}
      {health && (
        <p>
          API: {health.status} · Database: {health.database}
        </p>
      )}
    </main>
  )
}

export default App
