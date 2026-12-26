/**
 * The duration of the issue form (#477): days by default, another unit sent as validity_seconds
 * only, an error under 60 seconds, and a certificate of an hour renewed or duplicated as an hour.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { LABEL, P, choose, field, reviewAndIssue, type } from './issueFormTestUtils'

const mocks = vi.hoisted(() => ({ templates: [] }))

vi.mock('../../../services', () => ({
  templatesService: {
    getAll: vi.fn(() => Promise.resolve({ data: mocks.templates })),
    getForCA: vi.fn(() => Promise.resolve({ data: mocks.templates })),
  },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
  policiesService: { getEffective: vi.fn().mockResolvedValue({ data: { allowed_key_types: null, default_key_type: 'EC-P256' } }) },
  toolsService: { decodeCsr: vi.fn() },
  csrsService: { previewSans: vi.fn() },
}))

import { IssueCertificateForm } from '../IssueCertificateForm'

const t = (key) => key
const CAS = [{ id: 3, descr: 'Services CA', has_private_key: true }]
const unit = () => screen.getByRole('combobox', { name: 'common.duration.unit' })

function renderForm(props = {}) {
  const onSubmit = props.onSubmit || vi.fn().mockResolvedValue(undefined)
  render(<IssueCertificateForm cas={CAS} onCancel={() => {}} t={t} {...props} onSubmit={onSubmit} />)
  return onSubmit
}

const fill = () => {
  choose(LABEL.ca, '3')
  type(LABEL.cn, 'service.example.com')
}

describe('the duration of the issue form', () => {
  beforeEach(() => { mocks.templates = [] })

  it('is in days by default and sends validity_days', async () => {
    const onSubmit = renderForm()
    fill()
    expect(unit()).toHaveValue('days')
    type(LABEL.days, '30')
    const body = await reviewAndIssue(onSubmit)
    expect(body.validity_days).toBe(30)
    expect(body).not.toHaveProperty('validity_seconds')
  })

  it('sends a duration in hours as validity_seconds only', async () => {
    const onSubmit = renderForm()
    fill()
    choose('common.duration.unit', 'hours')
    type(LABEL.days, '4')
    const body = await reviewAndIssue(onSubmit)
    expect(body.validity_seconds).toBe(14400)
    expect(body).not.toHaveProperty('validity_days')
  })

  it('refuses under 60 seconds and stays on the first step', async () => {
    renderForm()
    fill()
    choose('common.duration.unit', 'seconds')
    type(LABEL.days, '59')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    expect(await screen.findByText('common.duration.tooShort')).toBeInTheDocument()
    expect(screen.queryByTestId('issue-review')).toBeNull()
    expect(field(LABEL.days)).toHaveAttribute('aria-invalid', 'true')
  })

  it('takes the exact duration of a template of an hour', async () => {
    mocks.templates = [{ id: 7, name: 'Short', template_type: 'web_server', validity_days: 1, validity_seconds: 3600, dn_template: {}, extensions_template: {} }]
    const onSubmit = renderForm()
    fill()
    await waitFor(() => expect(field(LABEL.days)).toHaveValue('1'))
    expect(unit()).toHaveValue('hours')
    const body = await reviewAndIssue(onSubmit)
    expect(body).toMatchObject({ template_id: 7, validity_seconds: 3600 })
    expect(body).not.toHaveProperty('validity_days')
  })

  it('duplicates a certificate of an hour as an hour', async () => {
    const onSubmit = renderForm({ initialData: { cn: 'short.example.com', ca_id: 3, validity_seconds: 3600 } })
    expect(field(LABEL.days)).toHaveValue('1')
    expect(unit()).toHaveValue('hours')
    const body = await reviewAndIssue(onSubmit)
    expect(body.validity_seconds).toBe(3600)
    expect(body).not.toHaveProperty('validity_days')
  })
})
