/*
 * Order Assistant: the agent searches for suppliers, recommends one for this buyer with evidence,
 * places the order and drafts the purchase-order email. A person approves the email before it is
 * sent; every step the agent takes is shown.
 */
import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { AgentRun, BuyerProfile, Component, ProcurementDocument, PurchaseOrder, Recommendation, SupplierMessage } from '../api/types'
import { ErrorMessage } from './ErrorMessage'
import { LoadingSpinner } from './LoadingSpinner'
import { Badge, Card, formatDate, formatMoney, formatNumber } from './ui'
import { CheckIcon, SparkIcon } from './icons'
import { useSession } from '../auth/session'

type Stage = 'search' | 'choose' | 'order' | 'email' | 'done'

const STEP_LABELS: Record<string, string> = {
  fallback: 'AI model',
  discover_suppliers: 'Searched supplier sources',
  recommend_suppliers: 'Ranked suppliers for you',
  draft_document: 'Drafted document',
  draft_message: 'Drafted email',
  create_rfqs: 'Drafted RFQs',
}

function stepText(step: AgentRun['steps'][number]): string {
  const r = step.result ?? {}
  if (!step.ok) return `Failed: ${r.error ?? 'unknown error'}`
  switch (step.tool) {
    case 'fallback':
      return r.note ?? 'Used the built-in playbook.'
    case 'discover_suppliers':
      return `${r.suppliers_found ?? 0} suppliers found${r.provider_errors?.length ? ` (${r.provider_errors.length} source unavailable)` : ''}`
    case 'recommend_suppliers':
      return `${r.recommendations?.length ?? 0} recommended, ${r.excluded?.length ?? 0} excluded by your requirements`
    case 'draft_document':
      return `${r.title ?? 'Document'} (#${r.document_id})`
    case 'draft_message':
      return `Waiting for your approval (#${r.message_id})`
    default:
      return 'Done'
  }
}

function AgentSteps({ run }: { run: AgentRun }) {
  return (
    <ol className="agent-steps">
      {run.steps.map((s, i) => (
        <li key={i} className={s.ok ? 'ok' : 'bad'}>
          <span className="agent-step-name">{STEP_LABELS[s.tool] ?? s.tool}</span>
          <span className="agent-step-text">{stepText(s)}</span>
        </li>
      ))}
    </ol>
  )
}

export function OrderAssistant({
  component,
  onChooseSupplier,
}: {
  component: Component
  onChooseSupplier: (supplierId: number) => void
}) {
  const { can } = useSession()
  const canRunAgent = can('ai.use')
  // Placing creates the PO, approves and places it, then the agent drafts the paperwork
  const canPlace = canRunAgent && can('po.create') && can('po.approve')
  const canSend = can('messages.send')
  const [buyer, setBuyer] = useState<BuyerProfile | null>(null)
  const [stage, setStage] = useState<Stage>('search')
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const [searchRun, setSearchRun] = useState<AgentRun | null>(null)
  const [recs, setRecs] = useState<Recommendation[]>([])
  const [chosen, setChosen] = useState<Recommendation | null>(null)
  const [quote, setQuote] = useState<{ quotation_id: number; price: number; currency: string } | null>(null)

  const [confirming, setConfirming] = useState(false)
  const [po, setPo] = useState<PurchaseOrder | null>(null)
  const [orderRun, setOrderRun] = useState<AgentRun | null>(null)
  const [message, setMessage] = useState<SupplierMessage | null>(null)
  const [doc, setDoc] = useState<ProcurementDocument | null>(null)
  const [showDoc, setShowDoc] = useState(false)

  useEffect(() => {
    api.getBuyers().then((list) => setBuyer(list[0] ?? null)).catch(() => setBuyer(null))
  }, [])

  const guard = async (label: string, fn: () => Promise<void>) => {
    setBusy(label)
    setError(null)
    try {
      await fn()
    } catch (e: any) {
      setError(e.message)
    } finally {
      setBusy(null)
    }
  }

  const search = () =>
    guard('search', async () => {
      const run = await api.runAgent('Find and recommend suppliers for this component', {
        component_id: component.id,
        buyer_profile_id: buyer?.id,
      })
      setSearchRun(run)
      if (run.status !== 'completed') throw new Error(run.summary ?? 'The agent could not finish.')
      const rec = run.steps.find((s) => s.tool === 'recommend_suppliers')?.result?.recommendations ?? []
      setRecs(rec)
      setStage('choose')
    })

  const choose = (r: Recommendation) =>
    guard('choose', async () => {
      const q = await api.getQuotationForSupplier(component.id, r.supplier_id)
      setChosen(r)
      setQuote({ quotation_id: q.quotation_id, price: q.price, currency: q.currency ?? 'USD' })
      onChooseSupplier(r.supplier_id)
      setStage('order')
    })

  const placeOrder = () =>
    guard('order', async () => {
      if (!chosen || !quote) return
      const created = await api.createPurchaseOrder({
        component_id: component.id,
        supplier_id: chosen.supplier_id,
        quotation_id: quote.quotation_id,
        quantity: component.quantity_required,
        unit_price: quote.price,
        required_inventory_date: component.required_date,
      })
      await api.updatePOStatus(created.id, 'APPROVED')
      const placed = await api.updatePOStatus(created.id, 'PLACED')
      setPo(placed)
      setConfirming(false)
      const run = await api.runAgent('Prepare the purchase order document and email it to the supplier', {
        supplier_id: chosen.supplier_id,
        component_id: component.id,
        purchase_order_id: placed.id,
        buyer_profile_id: buyer?.id,
      })
      setOrderRun(run)
      if (run.status !== 'completed') throw new Error(run.summary ?? 'The agent could not draft the order email.')
      const msgs = await api.getMessagesForPo(placed.id)
      const draft = msgs.find((m) => m.status === 'DRAFT') ?? msgs[0] ?? null
      setMessage(draft)
      if (draft?.document_id) setDoc(await api.getDocument(draft.document_id))
      setStage('email')
    })

  const approveAndSend = () =>
    guard('send', async () => {
      if (!message) return
      await api.approveMessage(message.id)
      setMessage(await api.sendMessage(message.id))
      setStage('done')
    })

  const steps: [Stage, string][] = [
    ['search', 'Find suppliers'],
    ['choose', 'Choose'],
    ['order', 'Place order'],
    ['email', 'Send email'],
  ]
  const order = ['search', 'choose', 'order', 'email', 'done']
  const at = order.indexOf(stage)

  return (
    <Card
      title={<span className="title-with-icon"><SparkIcon /> Order Assistant</span>}
      subtitle={
        buyer
          ? `Buying for ${buyer.company_name ?? buyer.name}${buyer.delivery_city ? `, delivering to ${buyer.delivery_city}` : ''}`
          : 'No buyer profile yet: recommendations use default priorities'
      }
      className="assistant"
    >
      <ol className="stepper" aria-label="Order steps">
        {steps.map(([key, label], i) => (
          <li key={key} className={i < at ? 'done' : i === at ? 'current' : ''} aria-current={i === at ? 'step' : undefined}>
            <span className="stepper-dot">{i < at ? <CheckIcon /> : i + 1}</span>
            {label}
          </li>
        ))}
      </ol>

      {stage === 'search' && (
        <div className="assistant-body">
          <p>
            The agent searches supplier sources for <strong>{component.component_name}</strong>, then ranks them
            for your priorities using their scores, quotes and documents (risk mentions included).
          </p>
          {canRunAgent ? (
            <button className="btn btn-primary" onClick={search} disabled={!!busy}>
              {busy === 'search' ? 'Searching...' : 'Find suppliers'}
            </button>
          ) : (
            <p className="muted">Owners, admins and procurement staff can run the Order Assistant.</p>
          )}
          {busy === 'search' && <LoadingSpinner label="Agent is searching and ranking..." />}
        </div>
      )}

      {searchRun && stage !== 'search' && (
        <details className="agent-run" open={stage === 'choose'}>
          <summary>
            Agent run #{searchRun.id} · {searchRun.mode === 'llm' ? 'AI model' : 'built-in playbook'}
          </summary>
          <AgentSteps run={searchRun} />
        </details>
      )}

      {stage === 'choose' && (
        <div className="assistant-body">
          {recs.length === 0 ? (
            <p className="muted">No supplier met your requirements. Relax them in the buyer profile and search again.</p>
          ) : (
            <ul className="rec-list">
              {recs.slice(0, 4).map((r) => (
                <li key={r.supplier_id} className={r.rank === 1 ? 'top' : ''}>
                  <div className="rec-head">
                    <span className={`rank-num ${r.rank === 1 ? 'top' : ''}`}>{r.rank}</span>
                    <span className="rec-name">{r.supplier_name}</span>
                    {r.rank === 1 && <Badge tone="success">Suggested</Badge>}
                    <span className="rec-score">{r.final_score.toFixed(0)}/100</span>
                  </div>
                  <p className="rec-why">{r.explanation}</p>
                  <div className="rec-foot">
                    <span className="rec-flags">
                      {r.risk_flags.map((f) => (
                        <Badge key={f} tone="warning">{f}</Badge>
                      ))}
                      {r.has_quotation ? <Badge tone="info">Has a quote</Badge> : <Badge>No quote yet</Badge>}
                    </span>
                    <button
                      className={`btn btn-sm ${r.rank === 1 ? 'btn-primary' : 'btn-secondary'}`}
                      onClick={() => choose(r)}
                      disabled={!r.has_quotation || !!busy}
                      title={r.has_quotation ? 'Order from this supplier' : 'Ask for a quote before ordering'}
                    >
                      {busy === 'choose' ? 'Loading quote...' : 'Choose'}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
          <button className="btn btn-ghost btn-sm" onClick={() => setStage('search')} disabled={!!busy}>
            Search again
          </button>
        </div>
      )}

      {stage === 'order' && chosen && quote && (
        <div className="assistant-body">
          <p>
            <strong>{chosen.supplier_name}</strong> quoted {formatMoney(quote.price, quote.currency)} per {component.unit}.{' '}
            {formatNumber(component.quantity_required)} {component.unit} comes to{' '}
            <strong>{formatMoney(quote.price * component.quantity_required, quote.currency)}</strong>, needed by{' '}
            {formatDate(component.required_date)}.
          </p>
          {confirming ? (
            <div className="confirm-box">
              <p>
                Place this order? It is approved and placed straight away, and the agent drafts the purchase
                order and the email to the supplier. Nothing is sent until you approve the email.
              </p>
              <div className="btn-row">
                <button className="btn btn-primary" onClick={placeOrder} disabled={!!busy}>
                  {busy === 'order' ? 'Placing and drafting...' : 'Confirm order'}
                </button>
                <button className="btn btn-secondary" onClick={() => setConfirming(false)} disabled={!!busy}>
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <div className="btn-row">
              {canPlace ? (
                <button className="btn btn-primary" onClick={() => setConfirming(true)}>
                  Place order with agent
                </button>
              ) : (
                <p className="muted">Owners, admins and procurement managers can place and approve orders.</p>
              )}
              <button className="btn btn-ghost" onClick={() => setStage('choose')}>
                Back
              </button>
            </div>
          )}
          {busy === 'order' && <LoadingSpinner label="Placing the order and drafting paperwork..." />}
        </div>
      )}

      {(stage === 'email' || stage === 'done') && po && message && (
        <div className="assistant-body">
          <p>
            Order <strong className="cell-mono">{po.po_number}</strong> placed with {chosen?.supplier_name} for{' '}
            {formatMoney(po.total_value, po.currency)}.
          </p>
          {orderRun && (
            <details className="agent-run">
              <summary>Agent run #{orderRun.id} · {orderRun.mode === 'llm' ? 'AI model' : 'built-in playbook'}</summary>
              <AgentSteps run={orderRun} />
            </details>
          )}
          <div className="email-preview">
            <div className="email-head">
              <span><span className="muted">To</span> {chosen?.supplier_name}</span>
              <span><span className="muted">Subject</span> {message.subject}</span>
              <Badge tone={message.status === 'SENT' ? 'success' : 'warning'}>
                {message.status === 'SENT' ? 'Sent' : 'Draft, needs approval'}
              </Badge>
            </div>
            <pre className="email-body">{message.body}</pre>
            {doc && (
              <div className="email-attachment">
                <button className="btn btn-ghost btn-sm" onClick={() => setShowDoc((v) => !v)}>
                  {showDoc ? 'Hide' : 'View'} attachment: {doc.title}
                </button>
                {showDoc && <pre className="email-body doc">{doc.content}</pre>}
              </div>
            )}
          </div>
          {stage === 'email' && !canSend ? (
            <p className="muted">Owners, admins and procurement managers can approve and send this email.</p>
          ) : stage === 'email' ? (
            <button className="btn btn-primary" onClick={approveAndSend} disabled={!!busy}>
              {busy === 'send' ? 'Sending...' : 'Approve & send email'}
            </button>
          ) : (
            <>
              <div className="callout callout-success" role="status">
                <span className="callout-icon"><CheckIcon /></span>
                <p className="callout-text">
                  Recorded as sent{message.sent_at ? ` at ${new Date(message.sent_at).toLocaleTimeString()}` : ''}. No
                  email service is connected yet, so it stays in the app's outbox and was not delivered.
                </p>
              </div>
              <button className="btn btn-primary" onClick={() => (window.location.hash = 'deliveries')}>
                Set up delivery and track it
              </button>
            </>
          )}
        </div>
      )}

      {error && <ErrorMessage message={error} />}
    </Card>
  )
}
