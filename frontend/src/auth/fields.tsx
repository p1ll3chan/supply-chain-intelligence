/* Form building blocks shared by the account and organization screens. */
import { useId, type InputHTMLAttributes, type ReactNode } from 'react'

export function TextField({
  label,
  hint,
  ...input
}: { label: string; hint?: ReactNode } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId()
  return (
    <div className="form-field">
      <label htmlFor={id}>{label}</label>
      <input id={id} {...input} />
      {hint && <p className="form-hint">{hint}</p>}
    </div>
  )
}

export function ChoiceField({
  label,
  value,
  onChange,
  options,
  hint,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  options: { value: string; label: string }[]
  hint?: ReactNode
}) {
  const id = useId()
  return (
    <div className="form-field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
      {hint && <p className="form-hint">{hint}</p>}
    </div>
  )
}

/** Error or success line under a form; announced to screen readers. */
export function FormMessage({ error, success }: { error?: string | null; success?: string | null }) {
  if (error) return <p className="form-message form-error" role="alert">{error}</p>
  if (success) return <p className="form-message form-success" role="status">{success}</p>
  return null
}

export const ROLES: { value: string; label: string; description: string }[] = [
  { value: 'OWNER', label: 'Owner', description: 'Everything, including billing and deleting the organization' },
  { value: 'ADMIN', label: 'Admin', description: 'Everything except billing and deleting the organization' },
  { value: 'PROCUREMENT_MANAGER', label: 'Procurement manager', description: 'Sourcing, RFQs, creating and approving orders' },
  { value: 'PROCUREMENT_OFFICER', label: 'Procurement officer', description: 'Sourcing, RFQs and creating orders; cannot approve' },
  { value: 'INVENTORY_MANAGER', label: 'Inventory manager', description: 'Stock levels and reorder planning' },
  { value: 'LOGISTICS_MANAGER', label: 'Logistics manager', description: 'Shipments, dispatch and tracking' },
  { value: 'VIEWER', label: 'Viewer', description: 'Read only' },
]

export function roleLabel(role: string): string {
  return ROLES.find((r) => r.value === role)?.label ?? role
}

export const PASSWORD_HINT = 'At least 12 characters. A short sentence works well.'
