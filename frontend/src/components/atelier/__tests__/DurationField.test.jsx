/**
 * The duration field (#477): an amount and its unit (seconds to years, days by default, no
 * months), the reminder under it, and its own error under 60 seconds.
 */
import { describe, it, expect, vi } from 'vitest'
import { useState } from 'react'
import { render, screen, fireEvent } from '@testing-library/react'
import i18next from 'i18next'
import en from '../../../i18n/locales/en.json'
import { DurationField } from '../DurationField'
import { durationBody } from '../../../lib/duration'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k, o) => i18n.t(k, o) }) }))
const i18n = i18next.createInstance()
i18n.init({ lng: 'en', resources: { en: { translation: en } }, interpolation: { escapeValue: false } })

function Host({ initial = { amount: '30', unit: 'days' }, onBody, ...props }) {
  const [value, setValue] = useState(initial)
  return (
    <>
      <DurationField id="dur" label="Validity" value={value} onChange={(v) => { setValue(v); onBody?.(durationBody(v)) }} {...props} />
      <output data-testid="body">{JSON.stringify(durationBody(value))}</output>
    </>
  )
}

const unit = () => screen.getByRole('combobox', { name: 'Unit' })
const amount = () => screen.getByLabelText('Validity', { selector: 'input' })
const body = () => JSON.parse(screen.getByTestId('body').textContent)

describe('DurationField', () => {
  it('offers seconds, minutes, hours, days and years, days by default, no months', () => {
    render(<Host />)
    expect([...unit().options].map((o) => o.value)).toEqual(['seconds', 'minutes', 'hours', 'days', 'years'])
    expect(unit()).toHaveValue('days')
    expect([...unit().options].map((o) => o.textContent)).not.toContain('months')
  })

  it('sends validity_days in days and validity_seconds in any other unit', () => {
    render(<Host />)
    expect(body()).toEqual({ validity_days: 30 })
    fireEvent.change(unit(), { target: { value: 'hours' } })
    expect(body()).toEqual({ validity_seconds: 108000 })
    fireEvent.change(amount(), { target: { value: '2' } })
    expect(body()).toEqual({ validity_seconds: 7200 })
    fireEvent.change(unit(), { target: { value: 'minutes' } })
    expect(body()).toEqual({ validity_seconds: 120 })
    fireEvent.change(unit(), { target: { value: 'years' } })
    expect(body()).toEqual({ validity_seconds: 63072000 })
    fireEvent.change(unit(), { target: { value: 'days' } })
    expect(body()).toEqual({ validity_days: 2 })
  })

  it('says under 60 seconds that a certificate lasts at least that, and names the error on the amount', () => {
    render(<Host initial={{ amount: '59', unit: 'seconds' }} />)
    expect(screen.getByText('A certificate lasts at least 60 seconds')).toBeInTheDocument()
    expect(amount()).toHaveAttribute('aria-invalid', 'true')
    expect(amount().getAttribute('aria-describedby')).toContain('err-dur')
    fireEvent.change(amount(), { target: { value: '60' } })
    expect(screen.queryByText('A certificate lasts at least 60 seconds')).toBeNull()
    expect(amount()).not.toHaveAttribute('aria-invalid')
  })

  it('draws the reminder in hours under two days, and names it on the amount', () => {
    render(<Host initial={{ amount: '3', unit: 'hours' }} />)
    expect(screen.getByTestId('validity-hint')).toHaveTextContent(/^≈ 3 hours, ends .+ if issued now$/)
    expect(amount().getAttribute('aria-describedby')).toContain('approx-dur')
    fireEvent.change(amount(), { target: { value: '' } })
    expect(screen.queryByTestId('validity-hint')).toBeNull()
  })

  it('keeps a page error before its own, and a reduced list of units', () => {
    render(<Host error="Too long for this CA" units={['days', 'years']} />)
    expect(screen.getByText('Too long for this CA')).toBeInTheDocument()
    expect([...unit().options].map((o) => o.value)).toEqual(['days', 'years'])
  })
})
