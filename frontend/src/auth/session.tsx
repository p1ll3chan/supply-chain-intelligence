/* Who is signed in and which organization they are working in. */
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { ApiError, SESSION_EXPIRED_EVENT, authApi } from '../api/client'
import type { CurrentOrganization, Me } from '../api/types'

export type SessionState =
  | { status: 'loading' }
  | { status: 'signed-out'; notice?: string }
  | { status: 'signed-in'; me: Me; org: CurrentOrganization | null }

interface SessionValue {
  state: SessionState
  /** Reload the account and the active organization from the server. */
  refresh: () => Promise<void>
  signedIn: (me: Me) => Promise<void>
  signOut: () => Promise<void>
  switchOrganization: (organizationId: number) => Promise<void>
  /** True when the member's role in the active organization grants this permission. */
  can: (permission: string) => boolean
}

const SessionContext = createContext<SessionValue | null>(null)

async function loadOrganization(me: Me): Promise<CurrentOrganization | null> {
  if (me.active_organization_id == null) return null
  try {
    return await authApi.currentOrganization()
  } catch (e) {
    // Suspended organization or membership removed elsewhere: fall back to onboarding
    if (e instanceof ApiError && (e.status === 403 || e.status === 409)) return null
    throw e
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<SessionState>({ status: 'loading' })

  const signedIn = useCallback(async (me: Me) => {
    setState({ status: 'signed-in', me, org: await loadOrganization(me) })
  }, [])

  const refresh = useCallback(async () => {
    try {
      await signedIn(await authApi.me())
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setState({ status: 'signed-out' })
      else setState({ status: 'signed-out', notice: e instanceof Error ? e.message : 'Could not reach the server.' })
    }
  }, [signedIn])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    const expired = () =>
      setState((s) => (s.status === 'signed-in'
        ? { status: 'signed-out', notice: 'Your session has ended. Sign in again to continue.' }
        : s))
    window.addEventListener(SESSION_EXPIRED_EVENT, expired)
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, expired)
  }, [])

  const signOut = useCallback(async () => {
    try {
      await authApi.logout()
    } finally {
      setState({ status: 'signed-out' })
    }
  }, [])

  const switchOrganization = useCallback(async (organizationId: number) => {
    await signedIn(await authApi.switchOrganization(organizationId))
  }, [signedIn])

  const can = useCallback(
    (permission: string) => state.status === 'signed-in' && !!state.org?.permissions.includes(permission),
    [state],
  )

  return (
    <SessionContext.Provider value={{ state, refresh, signedIn, signOut, switchOrganization, can }}>
      {children}
    </SessionContext.Provider>
  )
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext)
  if (!value) throw new Error('useSession must be used inside <SessionProvider>')
  return value
}
