/** The issue form recalls under its validity in days what that duration is and when it would end (#477). */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { LABEL, P, type } from './issueFormTestUtils'

vi.mock('../../../services', () => ({
  templatesService: { getAll: vi.fn(() => Promise.resolve({ data: [] })), getForCA: vi.fn(() => Promise.resolve({ data: [] })) },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
  policiesService: { getEffective: vi.fn().mockResolvedValue({ data: null }) },
  toolsService: { decodeCsr: vi.fn() },
}))

import { IssueCertificateForm } from '../IssueCertificateForm'

const t = (key, o) => (o && Object.keys(o).length ? `${key}:${JSON.stringify(o)}` : key)
const hint = () => screen.queryByTestId('validity-hint')

describe('the duration under the validity in days', () => {
  it('follows what is typed, and goes for a date or an empty field', () => {
    render(<IssueCertificateForm cas={[{ id: 1, descr: 'Root CA', has_private_key: true }]} onCancel={() => {}} onSubmit={vi.fn()} t={t} />)
    type(LABEL.days, '398')
    expect(hint().textContent).toContain('common.validityDaysHint')
    expect(screen.getByLabelText(LABEL.days).getAttribute('aria-describedby').split(' ')).toContain(hint().id)
    expect(hint().textContent).toMatch(/time\.long\.yearsMonths:.*time\.long\.years:.*count.*1.*time\.long\.months:.*count.*1/)
    type(LABEL.days, '30')
    expect(hint().textContent).toContain('time.long.days:{\\"count\\":30}')
    type(LABEL.days, '')
    expect(hint()).toBeNull()
    type(LABEL.days, '365')
    fireEvent.click(screen.getByRole('button', { name: `${P}useDate` }))
    expect(hint()).toBeNull()
  })
})

describe('under an authority without expiry (#497)', () => {
  it.each(['9999-12-31T23:59:59Z', '9999-12-31'])('says no authority limit for an end at %s', (end) => {
    render(<IssueCertificateForm cas={[{ id: 1, descr: 'Forever CA', has_private_key: true, valid_to: end }]}
      onCancel={() => {}} onSubmit={vi.fn()} t={t} />)
    expect(document.body.textContent).not.toContain(`${P}validityHintCa`)
    expect(document.body.textContent).toContain(`${P}validityHintEnd`)
    fireEvent.click(screen.getByRole('button', { name: `${P}useDate` }))
    // 9999-12-31 is the no-expiry day: the last date a finite certificate may end on is the day before
    expect(document.querySelector('input[type="date"]').getAttribute('max')).toBe('9999-12-30')
  })

  it('refuses an end date of 9999-12-31 instead of issuing for a day', async () => {
    render(<IssueCertificateForm cas={[{ id: 1, descr: 'Forever CA', has_private_key: true, valid_to: '9999-12-31T23:59:59Z' }]}
      onCancel={() => {}} onSubmit={vi.fn()} t={t} />)
    fireEvent.change(screen.getByLabelText(LABEL.ca), { target: { value: '1' } })
    type(LABEL.cn, 'service.example.com')
    fireEvent.click(screen.getByRole('button', { name: `${P}useDate` }))
    fireEvent.change(document.querySelector('input[type="date"]'), { target: { value: '9999-12-31' } })
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    expect(await screen.findByText(`${P}dateNoExpiry`)).toBeInTheDocument()
    expect(screen.queryByTestId('issue-review')).toBeNull()
  })
})
