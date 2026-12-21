/**
 * A failed test in an assistant: an alert that says it with the server's message, then Corriger
 * and Continuer quand même, both held while a call runs; a caller may add lines under the message.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k), i18n: { language: 'en' } }),
}))

import { TestVerdict } from '../TestVerdict'
import { TestVerdict as Exported } from '..'

const LOCALES = ['de', 'en', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const wizardKeys = (code) => JSON.parse(readFileSync(join(__dirname, '..', '..', '..', 'i18n', 'locales', `${code}.json`), 'utf8')).atelier.wizard

describe('TestVerdict', () => {
  it('says the test failed with its message, as an alert', () => {
    render(<TestVerdict message="Bad token" onFix={() => {}} onContinue={() => {}} />)
    const alert = screen.getByRole('alert')
    expect(alert).toHaveClass('notice', 'bad')
    expect(alert).toHaveTextContent('atelier.wizard.testFailed {"message":"Bad token"}')
  })

  it('says its reason in words, the server\'s message after Answer:, never the raw code', () => {
    render(<TestVerdict message="HEAD refused" reason="unreachable" onFix={() => {}} onContinue={() => {}} />)
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('connectionTest.reasons.unreachable connectionTest.answer {"message":"HEAD refused"}')
    expect(alert).not.toHaveTextContent('(unreachable)')
    expect(alert).not.toHaveTextContent('atelier.wizard.testFailed')
  })

  it('offers Fix and Continue anyway, each calling its own callback', () => {
    const onFix = vi.fn()
    const onContinue = vi.fn()
    render(<TestVerdict message="x" onFix={onFix} onContinue={onContinue} />)
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.fix' }))
    expect(onFix).toHaveBeenCalledTimes(1)
    expect(onContinue).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    expect(onContinue).toHaveBeenCalledTimes(1)
  })

  it('disables both choices while a call runs', () => {
    const onFix = vi.fn()
    const onContinue = vi.fn()
    render(<TestVerdict message="x" busy onFix={onFix} onContinue={onContinue} />)
    const fix = screen.getByRole('button', { name: 'atelier.wizard.fix' })
    const go = screen.getByRole('button', { name: 'atelier.wizard.continueAnyway' })
    expect(fix).toBeDisabled()
    expect(go).toBeDisabled()
    fireEvent.click(fix)
    fireEvent.click(go)
    expect(onFix).not.toHaveBeenCalled()
    expect(onContinue).not.toHaveBeenCalled()
  })

  it('takes lines under the message and another heading, inside the alert', () => {
    render(
      <TestVerdict heading={<span>zones failed</span>} onFix={() => {}} onContinue={() => {}}>
        <span>a.org: no zone</span>
      </TestVerdict>,
    )
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('zones failed')
    expect(alert).toContainElement(screen.getByText('a.org: no zone'))
    expect(alert).not.toHaveTextContent('atelier.wizard.testFailed')
  })

  it('marks Continue anyway as a write only when it writes', () => {
    const { unmount } = render(<TestVerdict message="x" onFix={() => {}} onContinue={() => {}} />)
    expect(screen.getByRole('button', { name: 'atelier.wizard.continueAnyway' })).not.toHaveAttribute('data-write')
    expect(screen.getByRole('button', { name: 'atelier.wizard.fix' })).not.toHaveAttribute('data-write')
    unmount()
    render(<TestVerdict message="x" continueWrite onFix={() => {}} onContinue={() => {}} />)
    expect(screen.getByRole('button', { name: 'atelier.wizard.continueAnyway' })).toHaveAttribute('data-write', '')
    expect(screen.getByRole('button', { name: 'atelier.wizard.fix' })).not.toHaveAttribute('data-write')
  })

  it('is exported from the atelier index', () => {
    expect(Exported).toBe(TestVerdict)
  })

  it('has its texts in the ten languages, the French colon after a non-breaking space', () => {
    for (const code of LOCALES) {
      const keys = wizardKeys(code)
      for (const k of ['testFailed', 'fix', 'continueAnyway']) expect(keys[k]?.trim(), `${code}.${k}`).toBeTruthy()
      expect(keys.testFailed, code).toContain('{{message}}')
    }
    expect(wizardKeys('fr').testFailed).toBe('Le test a échoué : {{message}}')
  })
})
