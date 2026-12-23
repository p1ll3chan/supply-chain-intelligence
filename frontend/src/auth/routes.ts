/* Hash routes for the signed-out screens and the links sent by email. */
export type AuthRoute = 'sign-in' | 'register' | 'forgot-password' | 'reset-password' | 'verify-email' | 'accept-invitation'

export const AUTH_ROUTES: AuthRoute[] = ['sign-in', 'register', 'forgot-password', 'reset-password', 'verify-email', 'accept-invitation']

export function go(route: string) {
  window.location.hash = route
}
