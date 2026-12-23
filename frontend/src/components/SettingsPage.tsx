/* Organization settings and the audit log. */
import { useEffect, useState } from 'react'
import { authApi } from '../api/client'
import type { AuditEntry } from '../api/types'
import { OrganizationForm } from '../auth/OrganizationForm'
import { useSession } from '../auth/session'
import { Badge, Card, PageHeader } from './ui'
import { ExchangeRatesCard, PlanCard, PreferencesCard } from './WorkspaceSettings'

function when(value: string): string {
  return new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

export function SettingsPage() {
  const { state, can, refresh } = useSession()
  const [audit, setAudit] = useState<AuditEntry[] | null>(null)
  const [auditError, setAuditError] = useState<string | null>(null)
  const canAudit = can('audit.view')

  useEffect(() => {
    if (!canAudit) return
    authApi.auditLog().then(setAudit).catch((e) => setAuditError(e instanceof Error ? e.message : 'Could not load.'))
  }, [canAudit])

  if (state.status !== 'signed-in' || !state.org) return null
  const org = state.org
  const manage = can('org.manage')

  return (
    <section>
      <PageHeader title="Workspace settings"
        description={manage ? 'Company details used across orders, reports and paperwork.'
          : 'Only owners and admins can change these settings.'} />
      <Card title={org.name} subtitle={`Workspace ID: ${org.slug}`}
        actions={<><Badge tone="info">{org.plan} plan</Badge> <Badge tone={org.status === 'active' ? 'success' : 'danger'}>{org.status}</Badge></>}>
        <OrganizationForm
          key={org.updated_at}
          readOnly={!manage}
          initial={{
            name: org.name, country: org.country, default_currency: org.default_currency, timezone: org.timezone,
            measurement_system: org.measurement_system, tax_jurisdiction: org.tax_jurisdiction,
          }}
          submitLabel="Save changes"
          onSubmit={async (values) => {
            await authApi.updateOrganization(values)
            await refresh()
            return 'Saved.'
          }}
        />
      </Card>
      <PlanCard />
      <PreferencesCard />
      <ExchangeRatesCard />
      {canAudit && (
        <Card title="Audit log" subtitle="Sign-ins, membership and settings changes in this workspace (latest first).">
          {auditError && <p className="form-message form-error">{auditError}</p>}
          {audit && audit.length === 0 && <p className="cell-muted">Nothing recorded yet.</p>}
          {audit && audit.length > 0 && (
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>When</th><th>Action</th><th>By user</th><th>Details</th></tr></thead>
                <tbody>
                  {audit.slice(0, 100).map((a) => (
                    <tr key={a.id}>
                      <td className="cell-muted">{when(a.created_at)}</td>
                      <td className="cell-mono">{a.action}</td>
                      <td className="cell-muted">{a.actor_user_id ?? '—'}</td>
                      <td className="cell-muted">{a.details ? Object.entries(a.details).map(([k, v]) => `${k}: ${String(v)}`).join(', ') : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </section>
  )
}
