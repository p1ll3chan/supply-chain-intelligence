import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { ReportView } from './ReportView'

const REPORT = [
  '**Quantitative Score Summary:**',
  'FACT: Acme has a final score of 86.68/100.',
  '- quality score: 89.36',
  '- lead time days: 63.64',
  '',
  '**Recommendation:** INTERPRETATION: Worth shortlisting.',
].join('\n')

describe('ReportView', () => {
  it('turns section markers, bullets and labels into elements', () => {
    const { container } = render(<ReportView text={REPORT} />)

    expect(screen.getByRole('heading', { name: 'Quantitative Score Summary' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Recommendation' })).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(screen.getByText('Fact')).toHaveClass('tag-fact')
    expect(screen.getByText('Interpretation')).toHaveClass('tag-interpretation')
    // No raw markdown markers left on screen
    expect(container.textContent).not.toContain('**')
    expect(container.textContent).not.toContain('FACT:')
  })

  it('renders markup in report text as plain text, not HTML', () => {
    const { container } = render(<ReportView text={'<img src=x onerror=alert(1)> **bold**'} />)
    expect(container.querySelector('img')).toBeNull()
    expect(screen.getByText('bold').tagName).toBe('STRONG')
  })
})
