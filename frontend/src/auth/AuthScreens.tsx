/* Screens for people who are not signed in yet, plus the links sent by email. */
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { ApiError, authApi } from '../api/client'
import { LogoMark } from '../components/icons'
import type { InvitationPreview } from '../api/types'
import { FormMessage, PASSWORD_HINT, TextField, roleLabel } from './fields'
import { go } from './routes'
import { useSession } from './session'


function message(e: unknown): string {
  return e instanceof Error ? e.message : 'Something went wrong. Try again.'
}

export function AuthLayout({ title, subtitle, children, footer }: {
  title: string
  subtitle?: ReactNode
  children: ReactNode
  footer?: ReactNode
}) {
  return (
    <div className="auth-shell">
      <main className="auth-card">
        <div className="auth-brand">
          <LogoMark />
          <span>Supply Chain Intelligence</span>
        </div>
        <h1 className="auth-title">{title}</h1>
        {subtitle && <p className="auth-subtitle">{subtitle}</p>}
        {children}
        {footer && <div className="auth-footer">{footer}</div>}
      </main>
    </div>
  )
}

export function SignIn({ notice, afterSignIn }: { notice?: string; afterSignIn?: () => void }) {
  const { signedIn } = useSession()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [unverified, setUnverified] = useState(false)
  const [sent, setSent] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    setSent(null)
    try {
      await signedIn(await authApi.login(email.trim(), password))
      afterSignIn?.()
    } catch (err) {
      setError(message(err))
      setUnverified(err instanceof ApiError && err.status === 403)
    } finally {
      setBusy(false)
    }
  }

  const resend = async () => {
    try {
      setSent((await authApi.resendVerification(email.trim())).message)
      setError(null)
    } catch (err) {
      setError(message(err))
    }
  }

  return (
    <AuthLayout
      title="Sign in"
      subtitle="Welcome back. Sign in to your procurement workspace."
      footer={<>New here? <a href="#register">Create an account</a></>}
    >
      {notice && <p className="form-message form-info" role="status">{notice}</p>}
      <form className="auth-form" onSubmit={submit}>
        <TextField label="Work email" type="email" autoComplete="email" required value={email}
          onChange={(e) => setEmail(e.target.value)} />
        <TextField label="Password" type="password" autoComplete="current-password" required value={password}
          onChange={(e) => setPassword(e.target.value)} />
        <FormMessage error={error} success={sent} />
        {unverified && !sent && (
          <button type="button" className="btn btn-secondary" onClick={resend}>Send the confirmation link again</button>
        )}
        <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
        <a className="auth-link" href="#forgot-password">Forgot your password?</a>
      </form>
    </AuthLayout>
  )
}

export function Register() {
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      setDone((await authApi.register(email.trim(), password, fullName.trim())).message)
    } catch (err) {
      setError(message(err))
    } finally {
      setBusy(false)
    }
  }

  if (done) {
    return (
      <AuthLayout title="Check your email" footer={<a href="#sign-in">Back to sign in</a>}>
        <p className="auth-text">{done}</p>
        <p className="auth-text muted">The link confirms <strong>{email}</strong> and expires in 48 hours.</p>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout
      title="Create your account"
      subtitle="You will set up your company's workspace next."
      footer={<>Already have an account? <a href="#sign-in">Sign in</a></>}
    >
      <form className="auth-form" onSubmit={submit}>
        <TextField label="Full name" autoComplete="name" value={fullName} onChange={(e) => setFullName(e.target.value)} />
        <TextField label="Work email" type="email" autoComplete="email" required value={email}
          onChange={(e) => setEmail(e.target.value)} />
        <TextField label="Password" type="password" autoComplete="new-password" required minLength={12}
          value={password} onChange={(e) => setPassword(e.target.value)} hint={PASSWORD_HINT} />
        <FormMessage error={error} />
        <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
          {busy ? 'Creating account…' : 'Create account'}
        </button>
      </form>
    </AuthLayout>
  )
}

export function ForgotPassword() {
  const [email, setEmail] = useState('')
  const [done, setDone] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      setDone((await authApi.forgotPassword(email.trim())).message)
    } catch (err) {
      setError(message(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      subtitle="We'll email you a link to choose a new password."
      footer={<a href="#sign-in">Back to sign in</a>}
    >
      {done ? (
        <p className="auth-text">{done}</p>
      ) : (
        <form className="auth-form" onSubmit={submit}>
          <TextField label="Work email" type="email" autoComplete="email" required value={email}
            onChange={(e) => setEmail(e.target.value)} />
          <FormMessage error={error} />
          <button type="submit" className="btn btn-primary btn-block" disabled={busy}>Send reset link</button>
        </form>
      )}
    </AuthLayout>
  )
}

export function ResetPassword({ token }: { token: string }) {
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [done, setDone] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (password !== confirm) {
      setError("The two passwords don't match.")
      return
    }
    setBusy(true)
    setError(null)
    try {
      setDone((await authApi.resetPassword(token, password)).message)
    } catch (err) {
      setError(message(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout title="Choose a new password" footer={<a href="#sign-in">Back to sign in</a>}>
      {!token ? (
        <FormMessage error="This link is incomplete. Request a new one from the sign-in page." />
      ) : done ? (
        <>
          <p className="auth-text">{done}</p>
          <a className="btn btn-primary btn-block" href="#sign-in">Sign in</a>
        </>
      ) : (
        <form className="auth-form" onSubmit={submit}>
          <TextField label="New password" type="password" autoComplete="new-password" required minLength={12}
            value={password} onChange={(e) => setPassword(e.target.value)} hint={PASSWORD_HINT} />
          <TextField label="Repeat new password" type="password" autoComplete="new-password" required
            value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          <FormMessage error={error} />
          <button type="submit" className="btn btn-primary btn-block" disabled={busy}>Save new password</button>
        </form>
      )}
    </AuthLayout>
  )
}

export function VerifyEmail({ token }: { token: string }) {
  const { state } = useSession()
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null)
  const started = useRef(false)

  useEffect(() => {
    if (started.current || !token) return   // tokens are single-use; StrictMode would send it twice
    started.current = true
    authApi.verifyEmail(token)
      .then((r) => setResult({ ok: true, text: r.message }))
      .catch((e) => setResult({ ok: false, text: message(e) }))
  }, [token])

  const next = state.status === 'signed-in' ? '#components' : '#sign-in'
  if (!token) {
    return (
      <AuthLayout title="Confirm your email" footer={<a href={next}>Continue</a>}>
        <FormMessage error="This link is incomplete. Open the link from the email again." />
      </AuthLayout>
    )
  }
  return (
    <AuthLayout title="Confirm your email">
      {!result && <p className="auth-text">Confirming…</p>}
      {result && <FormMessage error={result.ok ? null : result.text} success={result.ok ? result.text : null} />}
      {result && (
        <a className="btn btn-primary btn-block" href={next}>
          {state.status === 'signed-in' ? 'Continue' : 'Sign in'}
        </a>
      )}
    </AuthLayout>
  )
}

export function AcceptInvitation({ token }: { token: string }) {
  const { state, refresh } = useSession()
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState<InvitationPreview | null>(null)
  const signedInAs = state.status === 'signed-in' ? state.me.user.email : null

  useEffect(() => {
    if (!signedInAs || !token) return
    authApi.previewInvitation(token).then(setPreview).catch((e) => setError(message(e)))
  }, [signedInAs, token])

  if (state.status !== 'signed-in') {
    return <SignIn notice="Sign in with the email address the invitation was sent to. New here? Create an account first, then open the link again." />
  }

  const accept = async () => {
    setBusy(true)
    setError(null)
    try {
      await authApi.acceptInvitation(token)
      await refresh()
      go('components')
    } catch (e) {
      setError(message(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title={preview ? `Join ${preview.organization_name}` : 'Join an organization'}
      subtitle={<>You are signed in as <strong>{state.me.user.email}</strong>.</>}
      footer={<a href="#components">Not now</a>}
    >
      {preview && (
        <p className="auth-text">
          You're invited as <strong>{roleLabel(preview.role)}</strong>.
        </p>
      )}
      {preview && !preview.for_you && (
        <p className="form-message form-error" role="alert">
          This invitation was sent to {preview.email}. Sign out and sign in with that address to accept it.
        </p>
      )}
      <FormMessage error={error} />
      <button className="btn btn-primary btn-block" onClick={accept}
        disabled={busy || !token || !preview || !preview.for_you}>
        {busy ? 'Joining…' : 'Accept invitation'}
      </button>
    </AuthLayout>
  )
}
