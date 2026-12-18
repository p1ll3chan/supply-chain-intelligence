/* Shared presentational building blocks used by every page. */
import type { ReactNode } from 'react'
import { InboxIcon } from './icons'

export type Tone = 'success' | 'warning' | 'danger' | 'info' | 'neutral' | 'accent'

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string
  description?: string
  actions?: ReactNode
}) {
  return (
    <header className="page-header">
      <div>
        <h2 className="page-title">{title}</h2>
        {description && <p className="page-description">{description}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  )
}

export function Card({
  title,
  subtitle,
  actions,
  children,
  className = '',
  flush = false,
}: {
  title?: ReactNode
  subtitle?: ReactNode
  actions?: ReactNode
  children: ReactNode
  className?: string
  /** Remove body padding, e.g. for edge-to-edge tables */
  flush?: boolean
}) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="card-header">
          <div>
            {title && <h3 className="card-title">{title}</h3>}
            {subtitle && <p className="card-subtitle">{subtitle}</p>}
          </div>
          {actions && <div className="card-actions">{actions}</div>}
        </div>
      )}
      <div className={flush ? 'card-body flush' : 'card-body'}>{children}</div>
    </section>
  )
}

export function Stat({
  label,
  value,
  hint,
  tone,
}: {
  label: string
  value: ReactNode
  hint?: ReactNode
  tone?: Tone
}) {
  return (
    <div className="stat">
      <span className="stat-label">{label}</span>
      <span className={`stat-value ${tone ? `tone-${tone}` : ''}`}>{value}</span>
      {hint && <span className="stat-hint">{hint}</span>}
    </div>
  )
}

export function Badge({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string
  description?: string
  action?: ReactNode
}) {
  return (
    <div className="empty-state">
      <span className="empty-icon">
        <InboxIcon />
      </span>
      <p className="empty-title">{title}</p>
      {description && <p className="empty-description">{description}</p>}
      {action && <div className="empty-action">{action}</div>}
    </div>
  )
}

/** Labelled native select, styled to match the rest of the app. */
export function SelectField({
  label,
  value,
  onChange,
  placeholder,
  options,
}: {
  label: string
  value: number | null
  onChange: (value: number | null) => void
  placeholder: string
  options: { value: number; label: string }[]
}) {
  return (
    <label className="select-field">
      <span className="select-label">{label}</span>
      <select value={value ?? ''} onChange={(e) => onChange(Number(e.target.value) || null)}>
        <option value="">{placeholder}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  )
}

/** Horizontal bar for a 0-100 score. */
export function ScoreBar({ value, tone }: { value: number; tone?: Tone }) {
  const pct = Math.max(0, Math.min(100, value))
  return (
    <span className="score-bar" aria-hidden="true">
      <span className={`score-bar-fill fill-${tone ?? scoreTone(value)}`} style={{ width: `${pct}%` }} />
    </span>
  )
}

/** Tone for a 0-100 score: green when strong, amber when weak. */
export function scoreTone(value: number): Tone {
  if (value >= 80) return 'success'
  if (value >= 60) return 'accent'
  return 'warning'
}

/** "financial_stability_score" -> "Financial stability" */
export function metricLabel(key: string): string {
  const special: Record<string, string> = { moq: 'MOQ', lead_time_days: 'Lead time' }
  if (special[key]) return special[key]
  const words = key.replace(/_score$/, '').replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

export function formatNumber(value: number): string {
  return value.toLocaleString()
}

export function formatMoney(value: number, currency = 'USD'): string {
  // INR in Indian digit grouping (e.g. ₹6,90,000), everything else in the viewer's locale
  const locale = currency === 'INR' ? 'en-IN' : undefined
  return value.toLocaleString(locale, { style: 'currency', currency, maximumFractionDigits: 0 })
}
