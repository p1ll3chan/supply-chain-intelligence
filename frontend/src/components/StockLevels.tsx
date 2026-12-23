import { useEffect, useState } from 'react'
import { api, ApiError } from '../api/client'
import type { StockLevels } from '../api/types'
import { FormMessage, TextField } from '../auth/fields'
import { useSession } from '../auth/session'
import { Card } from './ui'

const FIELDS: [keyof StockLevels, string, string][] = [
  ['current_stock', 'Current stock', 'On hand now'],
  ['reserved_stock', 'Reserved', 'Promised to production'],
  ['safety_stock', 'Safety stock', 'Never go below this'],
  ['daily_consumption', 'Daily use', 'Units used per day'],
]

/** A component's stock levels; inventory-risk forecasts are worked out from them. */
export function StockLevelsCard({ componentId, componentName, onSaved }: {
  componentId: number
  componentName?: string
  onSaved: () => void
}) {
  const { can } = useSession()
  const manage = can('inventory.manage')
  const [form, setForm] = useState<Record<keyof StockLevels, string> | null>(null)
  const [exists, setExists] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    setForm(null)
    setError(null)
    api.getStockLevels(componentId)
      .then((s) => {
        setExists(true)
        setForm(Object.fromEntries(FIELDS.map(([k]) => [k, String(s[k])])) as Record<keyof StockLevels, string>)
      })
      .catch((e) => {
        if (!(e instanceof ApiError && e.status === 404)) setError(e.message)
        setExists(false)
        setForm({ current_stock: '', reserved_stock: '0', safety_stock: '0', daily_consumption: '' })
      })
  }, [componentId])

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!form) return
    setSaving(true)
    setError(null)
    try {
      await api.setStockLevels(componentId, Object.fromEntries(
        FIELDS.map(([k]) => [k, Number(form[k] || 0)])) as unknown as StockLevels)
      setExists(true)
      onSaved()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setSaving(false)
    }
  }

  if (!form) return null
  if (!manage && !exists) {
    return (
      <Card title="Stock levels">
        <p className="cell-muted">No stock levels recorded for {componentName ?? 'this component'} yet. Someone with inventory rights can add them.</p>
      </Card>
    )
  }
  return (
    <Card title="Stock levels" subtitle={exists ? undefined : `Enter stock levels for ${componentName ?? 'this component'} to see whether it runs out before the order arrives.`}>
      <form onSubmit={save} className="rate-form stock-form" aria-label="Stock levels">
        <fieldset disabled={!manage || saving} style={{ display: 'contents' }}>
          {FIELDS.map(([key, label, hint]) => (
            <TextField key={key} label={label} hint={hint} type="number" min={0} step="any"
              required={key === 'current_stock'} value={form[key]}
              onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
          ))}
        </fieldset>
        {manage && <button className="btn btn-primary" type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save stock levels'}</button>}
      </form>
      <FormMessage error={error} />
    </Card>
  )
}
