import { useState } from 'react'
import { ComponentsSection } from './components/ComponentsSection'
import { SupplierIntelligence } from './components/SupplierIntelligence'
import { PurchaseOrdersSection } from './components/PurchaseOrdersSection'
import { ArrivalPrediction } from './components/ArrivalPrediction'
import { InventoryRisk } from './components/InventoryRisk'
import './App.css'

type Tab = 'components' | 'suppliers' | 'orders' | 'prediction' | 'risk'

const TABS: { key: Tab; label: string }[] = [
  { key: 'components', label: 'Components' },
  { key: 'suppliers', label: 'Supplier Intelligence' },
  { key: 'orders', label: 'Purchase Orders' },
  { key: 'prediction', label: 'Arrival Prediction' },
  { key: 'risk', label: 'Inventory Risk' },
]

function App() {
  const [activeTab, setActiveTab] = useState<Tab>('components')

  return (
    <div className="app">
      <header className="app-header">
        <h1>Supply Chain Intelligence System</h1>
      </header>
      <nav className="tab-nav" role="tablist">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            role="tab"
            aria-selected={activeTab === tab.key}
            className={`tab-btn ${activeTab === tab.key ? 'active' : ''}`}
            onClick={() => setActiveTab(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </nav>
      <main className="tab-content" role="tabpanel">
        {activeTab === 'components' && <ComponentsSection />}
        {activeTab === 'suppliers' && <SupplierIntelligence />}
        {activeTab === 'orders' && <PurchaseOrdersSection />}
        {activeTab === 'prediction' && <ArrivalPrediction />}
        {activeTab === 'risk' && <InventoryRisk />}
      </main>
    </div>
  )
}

export default App
