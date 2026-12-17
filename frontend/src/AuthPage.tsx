import { useState, type FormEvent } from 'react'
import { logIn, signUp, type Account } from './api'

type Props = {
  onSignedIn: (account: Account) => void
  message?: string | null // e.g. "Can't reach Nookmark"
}

const MIN_PASSWORD = 8 // same rule as the API

export function AuthPage({ onSignedIn, message = null }: Props) {
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [showForgot, setShowForgot] = useState(false)

  const signingUp = mode === 'signup'

  function switchMode() {
    setMode(signingUp ? 'login' : 'signup')
    setError(null)
    setShowForgot(false)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!email.trim() || !password) return setError('Enter your email and password')
    if (signingUp && password.length < MIN_PASSWORD) {
      return setError(`Password must be at least ${MIN_PASSWORD} characters`)
    }
    setBusy(true)
    setError(null)
    try {
      const send = signingUp ? signUp : logIn
      onSignedIn(await send(email.trim(), password, remember))
    } catch (err) {
      setError((err as Error).message)
      setBusy(false)
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-frame">
        <section className="auth-side">
          <h1>{signingUp ? 'Create account' : 'Login'}</h1>
          <form className="auth-card" onSubmit={submit} noValidate>
            {message && !error && <p role="alert" className="error">{message}</p>}
            <label htmlFor="email">Email</label>
            <input id="email" type="email" autoComplete="email" placeholder="Type your email"
              value={email} onChange={(e) => setEmail(e.target.value)} maxLength={254} />

            <label htmlFor="password">Password</label>
            <input id="password" type="password" placeholder="Type your password"
              autoComplete={signingUp ? 'new-password' : 'current-password'}
              value={password} onChange={(e) => setPassword(e.target.value)} maxLength={128} />
            {signingUp && <p className="hint">At least {MIN_PASSWORD} characters. Longer is safer.</p>}

            <div className="auth-row">
              <label className="check">
                <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
                Remember me
              </label>
              {!signingUp && (
                <button type="button" className="link" onClick={() => setShowForgot(!showForgot)}>
                  Forgot password?
                </button>
              )}
            </div>
            {showForgot && (
              <p className="hint">
                Password reset by email isn't available yet. Whoever runs your Nookmark can set a
                new one with <code>python -m app.users reset-password your@email</code>.
              </p>
            )}

            {error && <p role="alert" className="error">{error}</p>}
            <button type="submit" className="primary" disabled={busy}>
              {signingUp ? 'Create account' : 'Log in'}
            </button>

            <div className="divider"><span>Or</span></div>
            <button type="button" className="secondary" onClick={switchMode} disabled={busy}>
              {signingUp ? 'I already have an account' : 'Create an account'}
            </button>
          </form>
        </section>
        {/* Decorative: the Nookmark logo (frontend/public/login-logo.png). */}
        <div className="auth-photo" aria-hidden="true" />
      </div>
    </div>
  )
}
