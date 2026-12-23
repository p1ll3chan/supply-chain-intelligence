/* Signed in but not part of any active organization yet: create one (or wait for an invitation). */
import { authApi } from '../api/client'
import { AuthLayout } from './AuthScreens'
import { OrganizationForm, browserDefaults } from './OrganizationForm'
import { roleLabel } from './fields'
import { useSession } from './session'

export function Onboarding() {
  const { state, refresh, switchOrganization, signOut } = useSession()
  if (state.status !== 'signed-in') return null
  const { me } = state
  const others = me.memberships.filter((m) => m.organization_id !== me.active_organization_id)
  const suspended = me.memberships.find((m) => m.organization_id === me.active_organization_id)

  return (
    <AuthLayout
      title="Set up your company"
      subtitle={<>Signed in as <strong>{me.user.email}</strong>. Create a workspace for your company. You can invite colleagues next.</>}
      footer={<button className="btn btn-ghost btn-sm" onClick={() => void signOut()}>Sign out</button>}
    >
      {suspended && suspended.organization_status !== 'active' && (
        <p className="form-message form-error" role="alert">
          {suspended.organization_name} is suspended. Contact support, or create another workspace.
        </p>
      )}
      {others.filter((m) => m.organization_status === 'active').length > 0 && (
        <div className="onboarding-existing">
          <p className="auth-text muted">Or open a workspace you already belong to:</p>
          {others.filter((m) => m.organization_status === 'active').map((m) => (
            <button key={m.organization_id} className="btn btn-secondary btn-block"
              onClick={() => void switchOrganization(m.organization_id)}>
              {m.organization_name} · {roleLabel(m.role)}
            </button>
          ))}
        </div>
      )}
      {!me.user.email_verified ? (
        <p className="form-message form-info">Confirm your email address first, using the link we sent you.</p>
      ) : (
        <OrganizationForm
          initial={{ name: '', ...browserDefaults() }}
          submitLabel="Create workspace"
          onSubmit={async (values) => {
            await authApi.createOrganization(values)
            await refresh()
            window.location.hash = 'components'
          }}
        />
      )}
      <p className="auth-text muted small">Invited by a colleague? Open the link in their email to join their workspace.</p>
    </AuthLayout>
  )
}
