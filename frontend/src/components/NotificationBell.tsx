/* Unread notices for the signed-in member, in the sidebar. Refreshes every minute. */
import { useCallback, useEffect, useRef, useState } from 'react'
import { authApi } from '../api/client'
import type { NotificationList } from '../api/types'
import { go } from '../auth/routes'

const REFRESH_MS = 60_000

function ago(value: string): string {
  const minutes = Math.round((Date.now() - new Date(value).getTime()) / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`
  return new Date(value).toLocaleDateString()
}

export function NotificationBell() {
  const [data, setData] = useState<NotificationList>({ unread: 0, items: [] })
  const [open, setOpen] = useState(false)
  const panel = useRef<HTMLDivElement>(null)

  const load = useCallback(() => {
    authApi.notifications().then(setData).catch(() => undefined)   // a missed refresh is harmless
  }, [])

  useEffect(() => {
    load()
    const timer = window.setInterval(load, REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [load])

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (panel.current && !panel.current.contains(e.target as Node)) setOpen(false)
    }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', esc)
    }
  }, [open])

  const openItem = async (id: number, link: string | null, unread: boolean) => {
    if (unread) {
      await authApi.markNotificationRead(id).catch(() => undefined)
      load()
    }
    setOpen(false)
    if (link) go(link.replace(/^#/, ''))
  }

  return (
    <div className="notif" ref={panel}>
      <button
        className="notif-button"
        aria-expanded={open}
        aria-haspopup="true"
        onClick={() => setOpen((o) => !o)}
      >
        <span>Notifications</span>
        {data.unread > 0 && <span className="notif-count" aria-label={`${data.unread} unread`}>{data.unread}</span>}
      </button>
      {open && (
        <div className="notif-panel" role="dialog" aria-label="Notifications">
          <div className="notif-panel-header">
            <strong>Notifications</strong>
            {data.unread > 0 && (
              <button className="link-button" onClick={() => authApi.markAllNotificationsRead().then(load)}>
                Mark all read
              </button>
            )}
          </div>
          {data.items.length === 0 ? (
            <p className="notif-empty">Nothing yet. You'll see approvals and delivery problems here.</p>
          ) : (
            <ul className="notif-list">
              {data.items.map((n) => (
                <li key={n.id}>
                  <button className={`notif-item ${n.read_at ? '' : 'unread'}`}
                    onClick={() => void openItem(n.id, n.link, !n.read_at)}>
                    <span className="notif-title">{n.title}</span>
                    {n.body && <span className="notif-body">{n.body}</span>}
                    <span className="notif-time">{ago(n.created_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
