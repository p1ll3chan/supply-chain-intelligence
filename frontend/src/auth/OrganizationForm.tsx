/* Organization details: used when creating a workspace and in Settings. */
import { useMemo, useState, type FormEvent } from 'react'
import type { OrganizationInput } from '../api/types'
import { ChoiceField, FormMessage, TextField } from './fields'

const COMMON_COUNTRIES: [string, string][] = [
  ['IN', 'India'], ['US', 'United States'], ['GB', 'United Kingdom'], ['DE', 'Germany'], ['FR', 'France'],
  ['NL', 'Netherlands'], ['IT', 'Italy'], ['ES', 'Spain'], ['AE', 'United Arab Emirates'], ['SA', 'Saudi Arabia'],
  ['SG', 'Singapore'], ['MY', 'Malaysia'], ['ID', 'Indonesia'], ['TH', 'Thailand'], ['VN', 'Vietnam'],
  ['CN', 'China'], ['JP', 'Japan'], ['KR', 'South Korea'], ['AU', 'Australia'], ['NZ', 'New Zealand'],
  ['CA', 'Canada'], ['MX', 'Mexico'], ['BR', 'Brazil'], ['ZA', 'South Africa'], ['NG', 'Nigeria'],
  ['KE', 'Kenya'], ['EG', 'Egypt'], ['TR', 'Turkey'], ['BD', 'Bangladesh'], ['LK', 'Sri Lanka'],
]

const CURRENCY_BY_COUNTRY: Record<string, string> = {
  IN: 'INR', US: 'USD', GB: 'GBP', DE: 'EUR', FR: 'EUR', NL: 'EUR', IT: 'EUR', ES: 'EUR', AE: 'AED', SA: 'SAR',
  SG: 'SGD', MY: 'MYR', ID: 'IDR', TH: 'THB', VN: 'VND', CN: 'CNY', JP: 'JPY', KR: 'KRW', AU: 'AUD', NZ: 'NZD',
  CA: 'CAD', MX: 'MXN', BR: 'BRL', ZA: 'ZAR', NG: 'NGN', KE: 'KES', EG: 'EGP', TR: 'TRY', BD: 'BDT', LK: 'LKR',
}

const IMPERIAL = new Set(['US', 'LR', 'MM'])

/** Old zone names browsers still report (CLDR), and their current names; the server stores the current one. */
const LEGACY_ZONES: Record<string, string> = {
  'Africa/Asmera': 'Africa/Asmara', 'America/Buenos_Aires': 'America/Argentina/Buenos_Aires',
  'America/Catamarca': 'America/Argentina/Catamarca', 'America/Cordoba': 'America/Argentina/Cordoba',
  'America/Godthab': 'America/Nuuk', 'America/Indianapolis': 'America/Indiana/Indianapolis',
  'America/Jujuy': 'America/Argentina/Jujuy', 'America/Louisville': 'America/Kentucky/Louisville',
  'America/Mendoza': 'America/Argentina/Mendoza', 'Asia/Calcutta': 'Asia/Kolkata', 'Asia/Katmandu': 'Asia/Kathmandu',
  'Asia/Rangoon': 'Asia/Yangon', 'Asia/Saigon': 'Asia/Ho_Chi_Minh', 'Atlantic/Faeroe': 'Atlantic/Faroe',
  'Europe/Kiev': 'Europe/Kyiv', 'Pacific/Enderbury': 'Pacific/Kanton', 'Pacific/Ponape': 'Pacific/Pohnpei',
  'Pacific/Truk': 'Pacific/Chuuk',
}
export const currentZoneName = (zone: string) => LEGACY_ZONES[zone] ?? zone

function supported(kind: 'currency' | 'timeZone', fallback: string[]): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (k: string) => string[] }
  try {
    return intl.supportedValuesOf ? intl.supportedValuesOf(kind) : fallback
  } catch {
    return fallback
  }
}

/** Sensible defaults from the browser: region from the language tag, zone from the clock. */
export function browserDefaults(): Omit<OrganizationInput, 'name'> {
  const region = (navigator.language.split('-')[1] ?? '').toUpperCase()
  const country = COMMON_COUNTRIES.some(([c]) => c === region) ? region : ''
  return {
    country: country || null,
    default_currency: CURRENCY_BY_COUNTRY[country] ?? 'USD',
    timezone: currentZoneName(Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'),
    measurement_system: IMPERIAL.has(country) ? 'imperial' : 'metric',
    tax_jurisdiction: null,
  }
}

export function OrganizationForm({
  initial,
  submitLabel,
  onSubmit,
  readOnly = false,
}: {
  initial: OrganizationInput
  submitLabel: string
  onSubmit: (values: OrganizationInput) => Promise<string | void>
  readOnly?: boolean
}) {
  const [values, setValues] = useState<OrganizationInput>(initial)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const currencies = useMemo(() => {
    const list = supported('currency', Object.values(CURRENCY_BY_COUNTRY))
    return values.default_currency && !list.includes(values.default_currency) ? [values.default_currency, ...list] : list
  }, [values.default_currency])
  const zones = useMemo(() => {
    const list = [...new Set(supported('timeZone', ['UTC']).map(currentZoneName))].sort()
    return values.timezone && !list.includes(values.timezone) ? [values.timezone, ...list] : list
  }, [values.timezone])

  const set = <K extends keyof OrganizationInput>(key: K, value: OrganizationInput[K]) =>
    setValues((v) => ({ ...v, [key]: value }))

  const pickCountry = (country: string) =>
    setValues((v) => ({
      ...v,
      country: country || null,
      // Picking a country also picks its usual currency and units (both can be changed after)
      default_currency: CURRENCY_BY_COUNTRY[country] ?? v.default_currency,
      measurement_system: IMPERIAL.has(country) ? 'imperial' : 'metric',
    }))

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    setSuccess(null)
    try {
      const msg = await onSubmit({ ...values, name: values.name.trim(), tax_jurisdiction: values.tax_jurisdiction?.trim() || null })
      if (msg) setSuccess(msg)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="org-form" onSubmit={submit}>
      <fieldset disabled={readOnly || busy}>
        <TextField label="Company name" required minLength={2} maxLength={200} value={values.name}
          onChange={(e) => set('name', e.target.value)} />
        <div className="form-grid">
          <ChoiceField label="Country" value={values.country ?? ''} onChange={pickCountry}
            options={[{ value: '', label: 'Not set' }, ...COMMON_COUNTRIES.map(([c, n]) => ({ value: c, label: n })),
              ...(values.country && !COMMON_COUNTRIES.some(([c]) => c === values.country)
                ? [{ value: values.country, label: values.country }] : [])]} />
          <ChoiceField label="Currency" value={values.default_currency ?? 'USD'}
            onChange={(v) => set('default_currency', v)} options={currencies.map((c) => ({ value: c, label: c }))}
            hint="Used for new purchase orders and reports." />
          <ChoiceField label="Time zone" value={values.timezone ?? 'UTC'} onChange={(v) => set('timezone', v)}
            options={zones.map((z) => ({ value: z, label: z.replace(/_/g, ' ') }))} />
          <ChoiceField label="Units" value={values.measurement_system ?? 'metric'}
            onChange={(v) => set('measurement_system', v)}
            options={[{ value: 'metric', label: 'Metric (kg, km)' }, { value: 'imperial', label: 'Imperial (lb, mi)' }]} />
        </div>
        <TextField label="Tax region (optional)" maxLength={40} placeholder="e.g. IN-KA or US-CA"
          value={values.tax_jurisdiction ?? ''} onChange={(e) => set('tax_jurisdiction', e.target.value)}
          hint="State or region for tax rules, such as GST place of supply." />
      </fieldset>
      <FormMessage error={error} success={success} />
      {!readOnly && (
        <div className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'Saving…' : submitLabel}</button>
        </div>
      )}
    </form>
  )
}
