/* Members of the active organization, their roles, and pending invitations. */
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { authApi } from '../api/client'
import type { Invitation, Member } from '../api/types'
import { ChoiceField, FormMessage, ROLES, TextField, roleLabel } from '../auth/fields'
import { useSession } from '../auth/session'
import { LoadingSpinner } from './LoadingSpinner'
import { Badge, Card, PageHeader, formatDate } from './ui'

export function TeamPage() {
  const { state, can, refresh } = useSession()
  const manage = can('members.manage')
  const myRole = state.status === 'signed-in' ? state.org?.role : undefined
  const myId = state.status === 'signed-in' ? state.me.user.id : undefined
  const [members, setMembers] = useState<Member[] | null>(null)
  const [invitations, setInvitations] = useState<Invitation[]>([])
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [email, setEmail] = useState('')
  const [role, setRole] = useState('PROCUREMENT_OFFICER')
  const [confirmRemove, setConfirmRemove] = useState<number | null>(null)

  // Only owners can hand out or take away the owner role (the server enforces this too)
  const assignable = ROLES.filter((r) => r.value !== 'OWNER' || myRole === 'OWNER')

  const load = useCallback(async () => {
    try {
      setMembers(await authApi.members())
      if (manage) setInvitations(await authApi.invitations())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the team.')
    }
  }, [manage])

  useEffect(() => {
    void load()
  }, [load])

  const act = async (fn: () => Promise<unknown>, done: string) => {
    setError(null)
    setNotice(null)
    try {
      await fn()
      setNotice(done)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That did not work.')
    }
  }

  const invite = (e: FormEvent) => {
    e.preventDefault()
    void act(async () => {
      await authApi.invite(email.trim(), role)
      setEmail('')
    }, `Invitation sent to ${email.trim()}.`)
  }

  return (
    <section>
      <PageHeader title="Team" description="People in this workspace and what each of them can do." />
      <FormMessage error={error} success={notice} />

      {manage && (
        <Card title="Invite a colleague" subtitle="They get an email with a link that expires in 7 days.">
          <form className="invite-form" onSubmit={invite}>
            <TextField label="Email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            <ChoiceField label="Role" value={role} onChange={setRole}
              options={assignable.map((r) => ({ value: r.value, label: r.label }))}
              hint={ROLES.find((r) => r.value === role)?.description} />
            <button type="submit" className="btn btn-primary">Send invitation</button>
          </form>
        </Card>
      )}

      <Card title="Members">
        {!members ? <LoadingSpinner /> : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr><th>Name</th><th>Email</th><th>Role</th><th>Joined</th>{manage && <th><span className="sr-only">Actions</span></th>}</tr>
              </thead>
              <tbody>
                {members.map((m) => {
                  const isMe = m.user_id === myId
                  const canEdit = manage && !isMe && (m.role !== 'OWNER' || myRole === 'OWNER')
                  return (
                    <tr key={m.membership_id}>
                      <td className="cell-strong">{m.full_name || '—'} {isMe && <Badge tone="accent">You</Badge>}</td>
                      <td className="cell-muted">{m.email}</td>
                      <td>
                        {canEdit ? (
                          <select aria-label={`Role for ${m.email}`} className="inline-select" value={m.role}
                            onChange={(e) => void act(() => authApi.changeRole(m.membership_id, e.target.value),
                              `${m.email} is now ${roleLabel(e.target.value)}.`)}>
                            {assignable.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                          </select>
                        ) : roleLabel(m.role)}
                      </td>
                      <td className="cell-muted">{formatDate(m.joined_at)}</td>
                      {manage && (
                        <td className="cell-actions">
                          {canEdit && (confirmRemove === m.membership_id ? (
                            <span className="inline-confirm">
                              <button className="btn btn-danger btn-sm" onClick={() => {
                                setConfirmRemove(null)
                                void act(() => authApi.removeMember(m.membership_id), `${m.email} was removed.`)
                              }}>Remove</button>
                              <button className="btn btn-secondary btn-sm" onClick={() => setConfirmRemove(null)}>Cancel</button>
                            </span>
                          ) : (
                            <button className="btn btn-ghost btn-sm" onClick={() => setConfirmRemove(m.membership_id)}>Remove</button>
                          ))}
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {members && myRole && (
          <p className="form-hint">Your role: {roleLabel(myRole)}.{' '}
            <button className="link-button" onClick={() => void refresh()}>Refresh permissions</button></p>
        )}
      </Card>

      {manage && invitations.length > 0 && (
        <Card title="Pending invitations">
          <div className="table-scroll">
            <table className="data-table">
              <thead><tr><th>Email</th><th>Role</th><th>Expires</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {invitations.map((i) => (
                  <tr key={i.id}>
                    <td>{i.email}</td>
                    <td>{roleLabel(i.role)}</td>
                    <td className="cell-muted">{formatDate(i.expires_at)}</td>
                    <td className="cell-actions">
                      <button className="btn btn-ghost btn-sm"
                        onClick={() => void act(() => authApi.revokeInvitation(i.id), `Invitation to ${i.email} revoked.`)}>
                        Revoke
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </section>
  )
}
