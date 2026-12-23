import { useState, useEffect, useRef } from 'react'
import { api } from '../api/client'
import type { Component } from '../api/types'
import { LoadingSpinner } from './LoadingSpinner'
import { ErrorMessage } from './ErrorMessage'
import { Badge, Card, EmptyState, PageHeader, Stat, formatDate, formatNumber } from './ui'
import { UploadIcon } from './icons'
import { useSession } from '../auth/session'

export function ComponentsSection() {
  const { can } = useSession()
  const canImport = can('bom.manage')
  const [components, setComponents] = useState<Component[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [importing, setImporting] = useState(false)
  const [importError, setImportError] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const load = () => {
    setLoading(true)
    setError(null)
    api.getComponents()
      .then(setComponents)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => { load() }, [])

  const handleImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setImporting(true)
    setImportError(null)
    try {
      await api.importComponents(file)
      load()
    } catch (err: any) {
      setImportError(err.message)
    } finally {
      setImporting(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const importButton = canImport && (
    <>
      <input
        ref={fileInputRef}
        type="file"
        accept=".xlsx,.xls"
        onChange={handleImport}
        hidden
        id="component-import-input"
      />
      <button
        className="btn btn-primary"
        onClick={() => fileInputRef.current?.click()}
        disabled={importing}
      >
        <UploadIcon />
        {importing ? 'Importing...' : 'Import Excel'}
      </button>
    </>
  )

  const header = (
    <PageHeader
      title="Components"
      description="The parts on your bill of materials, with how many you need and by when."
      actions={importButton || undefined}
    />
  )

  if (loading) return <section data-testid="components-section">{header}<LoadingSpinner /></section>
  if (error) return <section data-testid="components-section">{header}<ErrorMessage message={error} onRetry={load} /></section>

  const categories = new Set(components.map((c) => c.component_category))
  const totalUnits = components.reduce((sum, c) => sum + c.quantity_required, 0)
  const earliest = [...components].sort((a, b) => a.required_date.localeCompare(b.required_date))[0]

  return (
    <section data-testid="components-section">
      {header}
      {importError && <ErrorMessage message={importError} />}

      {components.length === 0 ? (
        <Card>
          <EmptyState
            title="No components yet"
            description={canImport
              ? 'Import an Excel BOM with component name, category, quantity, unit and required date.'
              : 'Owners, admins, procurement managers and inventory managers can import the bill of materials.'}
            action={importButton || undefined}
          />
        </Card>
      ) : (
        <>
          <div className="stat-grid">
            <Stat label="Components" value={components.length} />
            <Stat label="Categories" value={categories.size} />
            <Stat label="Units required" value={formatNumber(totalUnits)} />
            <Stat
              label="Earliest need date"
              value={formatDate(earliest?.required_date)}
              hint={earliest?.component_name}
            />
          </div>

          <Card title="Bill of materials" subtitle={`${components.length} components`} flush>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Category</th>
                    <th className="num">Qty required</th>
                    <th>Unit</th>
                    <th>Required by</th>
                  </tr>
                </thead>
                <tbody>
                  {components.map((c) => (
                    <tr key={c.id}>
                      <td className="cell-strong">{c.component_name}</td>
                      <td><Badge>{c.component_category}</Badge></td>
                      <td className="num">{formatNumber(c.quantity_required)}</td>
                      <td className="cell-muted">{c.unit}</td>
                      <td>{formatDate(c.required_date)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </section>
  )
}
