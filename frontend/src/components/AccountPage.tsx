/* The signed-in person's own account: name, password and active sessions. */
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { authApi } from '../api/client'
import type { AccountSession } from '../api/types'
import { FormMessage, PASSWORD_HINT, TextField } from '../auth/fields'
import { useSession } from '../auth/session'
import { Badge, Card, PageHeader } from './ui'

function device(agent: string | null): string {
  if (!agent) return 'Unknown device'
  const browser = /Firefox\//.test(agent) ? 'Firefox' : /Edg\//.test(agent) ? 'Edge'
    : /Chrome\//.test(agent) ? 'Chrome' : /Safari\//.test(agent) ? 'Safari' : 'Browser'
  const os = /Windows/.test(agent) ? 'Windows' : /Mac OS X|Macintosh/.test(agent) ? 'macOS'
    : /Android/.test(agent) ? 'Android' : /iPhone|iPad/.test(agent) ? 'iOS' : /Linux/.test(agent) ? 'Linux' : ''
  return os ? `${browser} on ${os}` : browser
}

export function AccountPage() {
  const { state, signedIn, signOut } = useSession()
  const me = state.status === 'signed-in' ? state.me : null
  const [name, setName] = useState(me?.user.full_name ?? '')
  const [profileMsg, setProfileMsg] = useState<{ error?: string; success?: string }>({})
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [pwMsg, setPwMsg] = useState<{ error?: string; success?: string }>({})
  const [sessions, setSessions] = useState<AccountSession[]>([])
  const [sessionError, setSessionError] = useState<string | null>(null)

  const loadSessions = useCallback(() => {
    authApi.sessions().then(setSessions).catch((e) => setSessionError(e instanceof Error ? e.message : 'Could not load.'))
  }, [])
  useEffect(loadSessions, [loadSessions])

  if (!me) return null

  const saveProfile = async (e: FormEvent) => {
    e.preventDefault()
    try {
      await signedIn(await authApi.updateProfile(name.trim()))
      setProfileMsg({ success: 'Saved.' })
    } catch (err) {
      setProfileMsg({ error: err instanceof Error ? err.message : 'Could not save.' })
    }
  }

  const changePassword = async (e: FormEvent) => {
    e.preventDefault()
    try {
      const r = await authApi.changePassword(current, next)
      setCurrent('')
      setNext('')
      setPwMsg({ success: r.message })
      loadSessions()
    } catch (err) {
      setPwMsg({ error: err instanceof Error ? err.message : 'Could not change the password.' })
    }
  }

  return (
    <section>
      <PageHeader title="Your account" description={me.user.email} />
      <div className="settings-grid">
        <Card title="Profile">
          <form className="auth-form" onSubmit={saveProfile}>
            <TextField label="Full name" autoComplete="name" value={name} maxLength={200}
              onChange={(e) => setName(e.target.value)} />
            <TextField label="Email" value={me.user.email} disabled
              hint={me.user.email_verified ? 'Confirmed.' : 'Not confirmed yet. Check your inbox.'} />
            <FormMessage error={profileMsg.error} success={profileMsg.success} />
            <div className="btn-row"><button type="submit" className="btn btn-primary">Save</button></div>
          </form>
        </Card>
        <Card title="Password" subtitle="Changing it signs you out on every other device.">
          <form className="auth-form" onSubmit={changePassword}>
            <TextField label="Current password" type="password" autoComplete="current-password" required
              value={current} onChange={(e) => setCurrent(e.target.value)} />
            <TextField label="New password" type="password" autoComplete="new-password" required minLength={12}
              value={next} onChange={(e) => setNext(e.target.value)} hint={PASSWORD_HINT} />
            <FormMessage error={pwMsg.error} success={pwMsg.success} />
            <div className="btn-row"><button type="submit" className="btn btn-primary">Change password</button></div>
          </form>
        </Card>
      </div>
      <Card title="Where you're signed in"
        actions={<button className="btn btn-secondary btn-sm" onClick={async () => {
          await authApi.logoutAll()
          await signOut().catch(() => undefined)
        }}>Sign out everywhere</button>}>
        {sessionError && <p className="form-message form-error">{sessionError}</p>}
        <div className="table-scroll">
          <table className="data-table">
            <thead><tr><th>Device</th><th>IP address</th><th>Last active</th><th><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.id}>
                  <td>{device(s.user_agent)} {s.current && <Badge tone="accent">This device</Badge>}</td>
                  <td className="cell-mono">{s.ip_address ?? '—'}</td>
                  <td className="cell-muted">{new Date(s.last_seen_at).toLocaleString()}</td>
                  <td className="cell-actions">
                    {!s.current && (
                      <button className="btn btn-ghost btn-sm"
                        onClick={() => authApi.revokeSession(s.id).then(loadSessions)}>Sign out</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </section>
  )
}
