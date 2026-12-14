/*
 * Renders the intelligence report's light markdown as React elements:
 * "**Section:** text" headings, "- " bullet lists, **bold**, and
 * FACT: / INTERPRETATION: labels. Text is never injected as HTML.
 */
import type { ReactNode } from 'react'

const LABELS: Record<string, string> = { FACT: 'Fact', INTERPRETATION: 'Interpretation' }

function inline(text: string, keyBase: string): ReactNode[] {
  const nodes: ReactNode[] = []
  // Leading FACT: / INTERPRETATION: becomes a small tag
  const label = /^(FACT|INTERPRETATION):\s*/.exec(text)
  if (label) {
    nodes.push(
      <span key={`${keyBase}-tag`} className={`report-tag tag-${label[1].toLowerCase()}`}>
        {LABELS[label[1]]}
      </span>,
    )
    text = text.slice(label[0].length)
  }
  text.split(/(\*\*[^*]+\*\*)/g).forEach((part, i) => {
    if (!part) return
    if (part.startsWith('**') && part.endsWith('**')) {
      nodes.push(<strong key={`${keyBase}-${i}`}>{part.slice(2, -2)}</strong>)
    } else {
      // Inline FACT:/INTERPRETATION: mid-sentence (LLM output) stays readable
      nodes.push(<span key={`${keyBase}-${i}`}>{part}</span>)
    }
  })
  return nodes
}

export function ReportView({ text }: { text: string }) {
  const blocks: ReactNode[] = []
  let list: string[] = []

  const flushList = () => {
    if (list.length === 0) return
    const items = list
    blocks.push(
      <ul key={`ul-${blocks.length}`} className="report-list">
        {items.map((item, i) => (
          <li key={i}>{inline(item, `li-${blocks.length}-${i}`)}</li>
        ))}
      </ul>,
    )
    list = []
  }

  text.split('\n').forEach((raw, idx) => {
    const line = raw.trim()
    if (!line) {
      flushList()
      return
    }
    const bullet = /^[-*•]\s+(.*)$/.exec(line)
    if (bullet) {
      list.push(bullet[1])
      return
    }
    flushList()
    // "**Heading:** optional text" or "## Heading"
    const heading = /^\*\*(.+?):?\*\*:?\s*(.*)$/.exec(line) ?? /^#{1,4}\s+(.*)()$/.exec(line)
    if (heading) {
      blocks.push(
        <h4 key={`h-${idx}`} className="report-heading">
          {heading[1].replace(/:$/, '')}
        </h4>,
      )
      if (heading[2]) {
        blocks.push(<p key={`p-${idx}`}>{inline(heading[2], `p-${idx}`)}</p>)
      }
      return
    }
    blocks.push(<p key={`p-${idx}`}>{inline(line, `p-${idx}`)}</p>)
  })
  flushList()

  return <div className="report">{blocks}</div>
}
