import { useEffect, useState, type ReactNode } from 'react'
import { ComponentsSection } from './components/ComponentsSection'
import { SupplierIntelligence } from './components/SupplierIntelligence'
import { PurchaseOrdersSection } from './components/PurchaseOrdersSection'
import { ArrivalPrediction } from './components/ArrivalPrediction'
import { InventoryRisk } from './components/InventoryRisk'
import { DeliveriesPage } from './components/DeliveriesPage'
import { TeamPage } from './components/TeamPage'
import { SettingsPage } from './components/SettingsPage'
import { AccountPage } from './components/AccountPage'
import { LoadingSpinner } from './components/LoadingSpinner'
import { NotificationBell } from './components/NotificationBell'
import {
  ChipIcon, LogoMark, MapIcon, OrdersIcon, SettingsIcon, SuppliersIcon, TeamIcon, TruckIcon, UserIcon, WarehouseIcon,
} from './components/icons'
import { AcceptInvitation, ForgotPassword, Register, ResetPassword, SignIn, VerifyEmail } from './auth/AuthScreens'
import { AUTH_ROUTES, type AuthRoute } from './auth/routes'
import { Onboarding } from './auth/Onboarding'
import { roleLabel } from './auth/fields'
import { SessionProvider, useSession } from './auth/session'
import './App.css'

type Tab = 'components' | 'suppliers' | 'orders' | 'deliveries' | 'prediction' | 'risk' | 'team' | 'settings' | 'account'

const TABS: { key: Tab; label: string; icon: ReactNode }[] = [
  { key: 'components', label: 'Components', icon: <ChipIcon /> },
  { key: 'suppliers', label: 'Supplier Intelligence', icon: <SuppliersIcon /> },
  { key: 'orders', label: 'Purchase Orders', icon: <OrdersIcon /> },
  { key: 'deliveries', label: 'Deliveries', icon: <MapIcon /> },
  { key: 'prediction', label: 'Arrival Prediction', icon: <TruckIcon /> },
  { key: 'risk', label: 'Inventory Risk', icon: <WarehouseIcon /> },
]

const WORKSPACE_TABS: { key: Tab; label: string; icon: ReactNode }[] = [
  { key: 'team', label: 'Team', icon: <TeamIcon /> },
  { key: 'settings', label: 'Settings', icon: <SettingsIcon /> },
  { key: 'account', label: 'Your account', icon: <UserIcon /> },
]

const ALL_TABS = [...TABS, ...WORKSPACE_TABS]

/** "#reset-password?token=abc" -> { route: 'reset-password', params: token=abc } */
function parseHash(): { route: string; params: URLSearchParams } {
  const raw = window.location.hash.replace(/^#/, '')
  const [route, query = ''] = raw.split('?')
  return { route, params: new URLSearchParams(query) }
}

function useHashRoute() {
  const [hash, setHash] = useState(parseHash)
  useEffect(() => {
    const onHashChange = () => setHash(parseHash())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])
  return hash
}

/** The active page lives in the URL hash so reloads and links keep it. */
function tabFromRoute(route: string): Tab {
  return ALL_TABS.some((t) => t.key === route) ? (route as Tab) : 'components'
}

function NavButton({ tab, active, onSelect }: { tab: { key: Tab; label: string; icon: ReactNode }; active: boolean; onSelect: (t: Tab) => void }) {
  return (
    <button
      id={`tab-${tab.key}`}
      role="tab"
      aria-selected={active}
      aria-controls="main-panel"
      className={`nav-item ${active ? 'active' : ''}`}
      onClick={() => onSelect(tab.key)}
    >
      {tab.icon}
      <span>{tab.label}</span>
    </button>
  )
}

function OrganizationSwitcher() {
  const { state, switchOrganization } = useSession()
  const [error, setError] = useState<string | null>(null)
  if (state.status !== 'signed-in' || !state.org) return null
  const active = state.me.memberships.filter((m) => m.organization_status === 'active')
  return (
    <div className="org-switcher">
      <label htmlFor="org-switcher" className="org-switcher-label">Workspace</label>
      {active.length > 1 ? (
        <select
          id="org-switcher"
          value={state.org.id}
          onChange={(e) => {
            setError(null)
            switchOrganization(Number(e.target.value)).catch((err) => setError(err instanceof Error ? err.message : 'Could not switch.'))
          }}
        >
          {active.map((m) => <option key={m.organization_id} value={m.organization_id}>{m.organization_name}</option>)}
        </select>
      ) : (
        <p id="org-switcher" className="org-switcher-name">{state.org.name}</p>
      )}
      <p className="org-switcher-role">{roleLabel(state.org.role)}</p>
      {error && <p className="org-switcher-error" role="alert">{error}</p>}
    </div>
  )
}

function Workspace({ route }: { route: string }) {
  const { state, signOut } = useSession()
  const activeTab = tabFromRoute(route)

  const selectTab = (tab: Tab) => {
    if (window.location.hash !== `#${tab}`) window.history.replaceState(null, '', `#${tab}`)
    window.dispatchEvent(new HashChangeEvent('hashchange'))
  }

  if (state.status !== 'signed-in' || !state.org) return null

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <LogoMark />
          <span className="brand-name">Supply Chain Intelligence System</span>
        </div>
        <OrganizationSwitcher />
        <NotificationBell key={state.org.id} />
        <nav className="nav" role="tablist" aria-orientation="vertical" aria-label="Sections">
          {TABS.map((tab) => <NavButton key={tab.key} tab={tab} active={activeTab === tab.key} onSelect={selectTab} />)}
          <p className="nav-group-label">Workspace</p>
          {WORKSPACE_TABS.map((tab) => <NavButton key={tab.key} tab={tab} active={activeTab === tab.key} onSelect={selectTab} />)}
        </nav>
        <div className="sidebar-footer">
          <p className="sidebar-user" title={state.me.user.email}>{state.me.user.full_name || state.me.user.email}</p>
          <button className="sidebar-signout" onClick={() => void signOut()}>Sign out</button>
        </div>
      </aside>
      <main className="main" id="main-panel" role="tabpanel" aria-labelledby={`tab-${activeTab}`}>
        {/* Keyed by organization so switching workspace reloads every page's data */}
        <div className="page" key={state.org.id}>
          {activeTab === 'components' && <ComponentsSection />}
          {activeTab === 'suppliers' && <SupplierIntelligence />}
          {activeTab === 'orders' && <PurchaseOrdersSection />}
          {activeTab === 'deliveries' && <DeliveriesPage />}
          {activeTab === 'prediction' && <ArrivalPrediction />}
          {activeTab === 'risk' && <InventoryRisk />}
          {activeTab === 'team' && <TeamPage />}
          {activeTab === 'settings' && <SettingsPage />}
          {activeTab === 'account' && <AccountPage />}
        </div>
      </main>
    </div>
  )
}

function Screens() {
  const { state } = useSession()
  const { route, params } = useHashRoute()
  const token = params.get('token') ?? ''

  // Links from emails work whether or not someone is signed in
  if (route === 'verify-email') return <VerifyEmail token={token} />
  if (route === 'reset-password') return <ResetPassword token={token} />

  if (state.status === 'loading') {
    return <div className="auth-shell"><LoadingSpinner /></div>
  }
  if (route === 'accept-invitation') return <AcceptInvitation token={token} />

  if (state.status === 'signed-out') {
    const authRoute = AUTH_ROUTES.includes(route as AuthRoute) ? (route as AuthRoute) : 'sign-in'
    if (authRoute === 'register') return <Register />
    if (authRoute === 'forgot-password') return <ForgotPassword />
    return <SignIn notice={state.notice} />
  }

  if (!state.org) return <Onboarding />
  return <Workspace route={route} />
}

function App() {
  return (
    <SessionProvider>
      <Screens />
    </SessionProvider>
  )
}

export default App
