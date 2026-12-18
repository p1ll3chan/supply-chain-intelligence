import { useEffect, useState, type ReactNode } from 'react'
import { ComponentsSection } from './components/ComponentsSection'
import { SupplierIntelligence } from './components/SupplierIntelligence'
import { PurchaseOrdersSection } from './components/PurchaseOrdersSection'
import { ArrivalPrediction } from './components/ArrivalPrediction'
import { InventoryRisk } from './components/InventoryRisk'
import { DeliveriesPage } from './components/DeliveriesPage'
import { ChipIcon, LogoMark, MapIcon, OrdersIcon, SuppliersIcon, TruckIcon, WarehouseIcon } from './components/icons'
import './App.css'

type Tab = 'components' | 'suppliers' | 'orders' | 'deliveries' | 'prediction' | 'risk'

const TABS: { key: Tab; label: string; icon: ReactNode }[] = [
  { key: 'components', label: 'Components', icon: <ChipIcon /> },
  { key: 'suppliers', label: 'Supplier Intelligence', icon: <SuppliersIcon /> },
  { key: 'orders', label: 'Purchase Orders', icon: <OrdersIcon /> },
  { key: 'deliveries', label: 'Deliveries', icon: <MapIcon /> },
  { key: 'prediction', label: 'Arrival Prediction', icon: <TruckIcon /> },
  { key: 'risk', label: 'Inventory Risk', icon: <WarehouseIcon /> },
]

/** The active page lives in the URL hash so reloads and links keep it. */
function tabFromHash(): Tab {
  const key = window.location.hash.replace('#', '')
  return TABS.some((t) => t.key === key) ? (key as Tab) : 'components'
}

function App() {
  const [activeTab, setActiveTab] = useState<Tab>(tabFromHash)

  useEffect(() => {
    const onHashChange = () => setActiveTab(tabFromHash())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  const selectTab = (tab: Tab) => {
    setActiveTab(tab)
    if (window.location.hash !== `#${tab}`) {
      window.history.replaceState(null, '', `#${tab}`)
    }
  }

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <LogoMark />
          <span className="brand-name">Supply Chain Intelligence System</span>
        </div>
        <nav className="nav" role="tablist" aria-orientation="vertical" aria-label="Sections">
          {TABS.map((tab) => (
            <button
              key={tab.key}
              id={`tab-${tab.key}`}
              role="tab"
              aria-selected={activeTab === tab.key}
              aria-controls="main-panel"
              className={`nav-item ${activeTab === tab.key ? 'active' : ''}`}
              onClick={() => selectTab(tab.key)}
            >
              {tab.icon}
              <span>{tab.label}</span>
            </button>
          ))}
        </nav>
        <p className="sidebar-footer">Procurement workspace</p>
      </aside>
      <main
        className="main"
        id="main-panel"
        role="tabpanel"
        aria-labelledby={`tab-${activeTab}`}
      >
        <div className="page">
          {activeTab === 'components' && <ComponentsSection />}
          {activeTab === 'suppliers' && <SupplierIntelligence />}
          {activeTab === 'orders' && <PurchaseOrdersSection />}
          {activeTab === 'deliveries' && <DeliveriesPage />}
          {activeTab === 'prediction' && <ArrivalPrediction />}
          {activeTab === 'risk' && <InventoryRisk />}
        </div>
      </main>
    </div>
  )
}

export default App
