/* Settings sections added in SaaS phase 6: plan and usage, preferences, exchange rates. */
import { useEffect, useMemo, useState } from 'react'
import { authApi } from '../api/client'
import type { AIUsageSummary, BillingOverview, ExchangeRate, PreferenceOptions, Preferences } from '../api/types'
import { FormMessage, TextField } from '../auth/fields'
import { useSession } from '../auth/session'
import { Badge, Card, formatDate, metricLabel } from './ui'

const errorText = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong.')

const LIMIT_LABELS: Record<string, string> = {
  members: 'Team members (incl. open invitations)',
  suppliers: 'Suppliers',
  bom_imports_per_month: 'BOM imports this month',
  predictions_per_month: 'Delivery predictions this month',
  ai_requests_per_month: 'AI requests this month',
}

const FEATURE_LABELS: Record<string, string> = {
  supplier_scoring: 'Supplier scoring',
  purchase_orders: 'Purchase orders',
  delivery_tracking: 'Delivery tracking',
  ai_supplier_intelligence: 'AI supplier intelligence and agent',
  delivery_predictions: 'Unlimited delivery predictions',
  roq_automation: 'Reorder automation',
  team_roles: 'Team roles',
  dedicated_integrations: 'Dedicated integrations',
  advanced_analytics: 'Advanced analytics',
  custom_permissions: 'Custom permissions',
  advanced_automation: 'Advanced automation',
  priority_support: 'Priority support',
}

function Meter({ label, used, limit }: { label: string; used: number; limit: number | null | undefined }) {
  const unlimited = limit === null || limit === undefined
  const pct = unlimited || limit === 0 ? (limit === 0 ? 100 : 0) : Math.min(100, (used / limit) * 100)
  const tone = !unlimited && used >= (limit ?? 0) ? 'danger' : pct >= 80 ? 'warning' : 'accent'
  return (
    <div className="meter">
      <div className="meter-head">
        <span>{label}</span>
        <span className="cell-muted">
          {limit === 0 ? 'Not included' : unlimited ? `${used} · unlimited` : `${used} of ${limit}`}
        </span>
      </div>
      {!unlimited && (
        <span className="score-bar" aria-hidden="true">
          <span className={`score-bar-fill fill-${tone}`} style={{ width: `${pct}%` }} />
        </span>
      )}
    </div>
  )
}

/** Current plan, usage against its limits, and the ways to change it. */
export function PlanCard() {
  const { can, refresh } = useSession()
  const [data, setData] = useState<BillingOverview | null>(null)
  const [ai, setAi] = useState<AIUsageSummary | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const returned = new URLSearchParams(window.location.hash.split('?')[1] ?? '').get('billing')
  const billingRights = can('org.billing')

  useEffect(() => {
    authApi.billing().then(setData).catch((e) => setError(errorText(e)))
    authApi.aiUsage().then(setAi).catch(() => undefined)
    if (returned === 'success') void refresh()   // the plan changes once the provider confirms
  }, [returned, refresh])

  const go = async (kind: 'checkout' | 'portal', plan?: string) => {
    setBusy(plan ?? kind)
    setError(null)
    try {
      const { url } = kind === 'checkout' ? await authApi.checkout(plan!) : await authApi.billingPortal()
      window.location.assign(url)              // the provider's hosted page; no card details here
    } catch (e) {
      setError(errorText(e))
      setBusy(null)
    }
  }

  if (!data) {
    return <Card title="Plan and usage">{error ? <FormMessage error={error} /> : <p className="cell-muted">Loading…</p>}</Card>
  }
  const sub = data.subscription
  return (
    <Card title="Plan and usage" subtitle={`Monthly allowances reset on the 1st (UTC). Period: ${data.period}.`}
      actions={<Badge tone="info">{data.plan.name}</Badge>}>
      {returned === 'success' && (
        <p className="form-message form-success" role="status">
          Thanks. Your plan changes as soon as the payment provider confirms the payment, usually within a minute.
        </p>
      )}
      {returned === 'cancelled' && <p className="form-message" role="status">Checkout was cancelled; nothing changed.</p>}
      <div className="meters">
        {Object.keys(LIMIT_LABELS).map((key) => (
          <Meter key={key} label={LIMIT_LABELS[key]} used={data.usage[key] ?? 0} limit={data.plan.limits[key]} />
        ))}
      </div>
      {sub && (
        <p className="cell-muted">
          Subscription: {sub.status} via {sub.provider}
          {sub.current_period_end && ` · ${sub.cancel_at_period_end ? 'ends' : 'renews'} ${formatDate(sub.current_period_end)}`}
          {sub.can_manage_online && billingRights && (
            <> · <button className="link-button" disabled={busy !== null} onClick={() => void go('portal')}>
              Manage payment details and invoices</button></>
          )}
        </p>
      )}
      <div className="plan-grid">
        {data.plans.map((p) => {
          const current = p.code === data.plan.code
          return (
            <div key={p.code} className={`plan-option ${current ? 'current' : ''}`}>
              <div className="plan-option-head">
                <strong>{p.name}</strong>
                {current && <Badge tone="success">Current</Badge>}
              </div>
              <p className="cell-muted">{p.description}</p>
              <ul className="plan-features">
                {p.features.map((f) => <li key={f}>{FEATURE_LABELS[f] ?? f}</li>)}
              </ul>
              {!current && billingRights && p.available_online && (
                <button className="btn btn-primary" disabled={busy !== null} onClick={() => void go('checkout', p.code)}>
                  {busy === p.code ? 'Opening checkout…' : `Switch to ${p.name}`}
                </button>
              )}
              {!current && !p.self_serve && <p className="cell-muted">Contact sales to set this up.</p>}
            </div>
          )
        })}
      </div>
      {!data.payments_enabled && (
        <p className="cell-muted">Online payments aren't set up on this platform yet. To change plans, contact support.</p>
      )}
      {data.payments_enabled && !billingRights && (
        <p className="cell-muted">Only the workspace owner can change the plan.</p>
      )}
      <FormMessage error={error} />
      {ai && ai.by_feature.length > 0 && (
        <div className="table-scroll">
          <table className="data-table">
            <caption className="table-caption">AI requests, last {ai.days} days</caption>
            <thead><tr><th>Feature</th><th>Outcome</th><th className="num">Requests</th><th className="num">Tokens in / out</th><th className="num">Avg time</th></tr></thead>
            <tbody>
              {ai.by_feature.map((r) => (
                <tr key={`${r.feature}-${r.status}`}>
                  <td>{r.feature === 'supplier_report' ? 'Supplier reports' : r.feature === 'agent' ? 'Procurement agent' : r.feature}</td>
                  <td>{r.status}</td>
                  <td className="num">{r.requests}</td>
                  <td className="num">{r.input_tokens.toLocaleString()} / {r.output_tokens.toLocaleString()}</td>
                  <td className="num">{r.avg_latency_ms != null ? `${(r.avg_latency_ms / 1000).toFixed(1)} s` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

/** Scoring weights, risk thresholds, AI and procurement defaults for the workspace. */
export function PreferencesCard() {
  const { can } = useSession()
  const manage = can('org.manage')
  const [prefs, setPrefs] = useState<Preferences | null>(null)
  const [options, setOptions] = useState<PreferenceOptions | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    Promise.all([authApi.preferences(), authApi.preferenceOptions()])
      .then(([p, o]) => { setPrefs(p); setOptions(o) })
      .catch((e) => setError(errorText(e)))
  }, [])

  const total = useMemo(
    () => (prefs ? Object.values(prefs.scoring_weights).reduce((a, b) => a + (Number(b) || 0), 0) : 0), [prefs])

  if (!prefs || !options) {
    return <Card title="Preferences">{error ? <FormMessage error={error} /> : <p className="cell-muted">Loading…</p>}</Card>
  }
  const set = (fn: (p: Preferences) => Preferences) => { setSaved(null); setPrefs(fn(prefs)) }
  const setWeight = (metric: string, value: string) => set((p) => {
    const weights = { ...p.scoring_weights }
    const n = Number(value)
    if (value === '' || n === 0) delete weights[metric]
    else weights[metric] = n
    return { ...p, scoring_weights: weights }
  })
  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      setPrefs(await authApi.updatePreferences(prefs))
      setSaved('Saved. New scores, alerts and AI requests use these settings.')
    } catch (err) {
      setError(errorText(err))
    } finally {
      setSaving(false)
    }
  }
  const modelOptions = (purpose: 'report' | 'agent') => [
    { value: '', label: `Platform default (${options.default_models[purpose]})` },
    ...options.ai_models.filter((m) => m !== options.default_models[purpose]).map((m) => ({ value: m, label: m })),
  ]

  return (
    <Card title="Preferences" subtitle={manage ? 'Defaults for scoring, alerts, AI and paperwork in this workspace.'
      : 'Only owners and admins can change these.'}>
      <form onSubmit={save} className="prefs-form">
        <fieldset disabled={!manage || saving}>
          <legend>Supplier scoring weights (%)</legend>
          <p className="form-hint">Used when someone scores suppliers without choosing weights. They must add up to 100.</p>
          <div className="weights-grid">
            {options.scoring_metrics.map((m) => (
              <TextField key={m} label={metricLabel(m)} type="number" min={0} max={100} step="any"
                value={prefs.scoring_weights[m] ?? ''} onChange={(e) => setWeight(m, e.target.value)} />
            ))}
          </div>
          <p className={`weights-total ${Math.abs(total - 100) > 0.01 ? 'form-error' : 'cell-muted'}`} aria-live="polite">
            Total: {Math.round(total * 100) / 100}%
          </p>
        </fieldset>
        <fieldset disabled={!manage || saving}>
          <legend>Delivery alerts</legend>
          <div className="weights-grid">
            <TextField label="Flag as “watch” at delay probability (%)" type="number" min={5} max={99}
              value={Math.round(prefs.risk.watch_delay_probability * 100)}
              onChange={(e) => set((p) => ({ ...p, risk: { ...p.risk, watch_delay_probability: Number(e.target.value) / 100 } }))} />
            <TextField label="Days late before action is needed" type="number" min={0} max={60} step="0.5"
              value={prefs.risk.act_after_delay_days}
              onChange={(e) => set((p) => ({ ...p, risk: { ...p.risk, act_after_delay_days: Number(e.target.value) } }))} />
          </div>
        </fieldset>
        <fieldset disabled={!manage || saving}>
          <legend>AI</legend>
          <label className="checkbox-row">
            <input type="checkbox" checked={prefs.ai.enabled}
              onChange={(e) => set((p) => ({ ...p, ai: { ...p.ai, enabled: e.target.checked } }))} />
            Use AI for supplier reports and the procurement agent (off: built-in rules only, no data sent to an AI provider)
          </label>
          <div className="weights-grid">
            {(['report', 'agent'] as const).map((purpose) => {
              const key = purpose === 'report' ? 'report_model' : 'agent_model'
              return (
                <div className="form-field" key={purpose}>
                  <label htmlFor={`model-${purpose}`}>{purpose === 'report' ? 'Supplier report model' : 'Agent model'}</label>
                  <select id={`model-${purpose}`} value={prefs.ai[key] ?? ''} disabled={!prefs.ai.enabled}
                    onChange={(e) => set((p) => ({ ...p, ai: { ...p.ai, [key]: e.target.value || null } }))}>
                    {modelOptions(purpose).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                </div>
              )
            })}
          </div>
        </fieldset>
        <fieldset disabled={!manage || saving}>
          <legend>Paperwork</legend>
          <TextField label="Default payment terms (days)" type="number" min={0} max={365}
            value={prefs.procurement.default_payment_days}
            onChange={(e) => set((p) => ({ ...p, procurement: { default_payment_days: Number(e.target.value) } }))}
            hint="Indian micro and small suppliers are capped at 45 days by the MSMED Act, whatever this says." />
        </fieldset>
        <FormMessage error={error} success={saved} />
        {manage && <button className="btn btn-primary" type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save preferences'}</button>}
      </form>
    </Card>
  )
}

/** Exchange rates the workspace records; orders keep the rate they were created with. */
export function ExchangeRatesCard() {
  const { state, can } = useSession()
  const manage = can('org.manage')
  const orgCurrency = state.status === 'signed-in' && state.org ? state.org.default_currency : 'USD'
  const [rates, setRates] = useState<ExchangeRate[] | null>(null)
  const [form, setForm] = useState({ base_currency: '', quote_currency: orgCurrency, rate: '',
    effective_date: new Date().toISOString().slice(0, 10) })
  const [error, setError] = useState<string | null>(null)

  const load = () => authApi.exchangeRates().then(setRates).catch((e) => setError(errorText(e)))
  useEffect(() => { void load() }, [])

  const add = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    try {
      await authApi.addExchangeRate({ ...form, base_currency: form.base_currency.toUpperCase(),
        quote_currency: form.quote_currency.toUpperCase() })
      setForm((f) => ({ ...f, base_currency: '', rate: '' }))
      await load()
    } catch (err) {
      setError(errorText(err))
    }
  }

  return (
    <Card title="Exchange rates"
      subtitle={`Used to show orders in ${orgCurrency} and to compare quotes in different currencies. An order keeps the rate it was created with; changing rates never alters past orders.`}>
      {rates && rates.length === 0 && <p className="cell-muted">No rates yet. Orders in other currencies show without a {orgCurrency} figure.</p>}
      {rates && rates.length > 0 && (
        <div className="table-scroll">
          <table className="data-table">
            <thead><tr><th>Pair</th><th className="num">Rate</th><th>From</th><th>Source</th>{manage && <th />}</tr></thead>
            <tbody>
              {rates.map((r) => (
                <tr key={r.id}>
                  <td className="cell-mono">1 {r.base_currency} = {r.quote_currency}</td>
                  <td className="num cell-mono">{Number(r.rate)}</td>
                  <td>{formatDate(r.effective_date)}</td>
                  <td className="cell-muted">{r.source}</td>
                  {manage && (
                    <td><button className="link-button" onClick={() => authApi.deleteExchangeRate(r.id).then(load).catch((e) => setError(errorText(e)))}
                      aria-label={`Delete ${r.base_currency} to ${r.quote_currency} rate from ${r.effective_date}`}>Delete</button></td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {manage && (
        <form onSubmit={add} className="rate-form">
          <TextField label="From currency" placeholder="EUR" maxLength={3} required value={form.base_currency}
            onChange={(e) => setForm({ ...form, base_currency: e.target.value })} />
          <TextField label="To currency" maxLength={3} required value={form.quote_currency}
            onChange={(e) => setForm({ ...form, quote_currency: e.target.value })} />
          <TextField label="Rate" inputMode="decimal" placeholder="1.08" required value={form.rate}
            onChange={(e) => setForm({ ...form, rate: e.target.value })} />
          <TextField label="Valid from" type="date" required value={form.effective_date}
            onChange={(e) => setForm({ ...form, effective_date: e.target.value })} />
          <button className="btn btn-primary" type="submit">Add rate</button>
        </form>
      )}
      <FormMessage error={error} />
    </Card>
  )
}
