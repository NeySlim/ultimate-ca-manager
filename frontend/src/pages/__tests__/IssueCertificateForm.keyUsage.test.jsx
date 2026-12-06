/** #474: the Key usage setting of the issue form, empty unless ticked, and its Review row. */
import { describe, it, expect, vi, beforeAll, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup, within } from '@testing-library/react'
import { IssueCertificateForm } from '../certificates/IssueCertificateForm'
import { LABEL, P, choose, openAdvanced, reviewAndIssue, toReview, type } from '../certificates/__tests__/issueFormTestUtils'

vi.mock('../../services', () => ({
  templatesService: {
    getAll: vi.fn().mockResolvedValue({ data: [] }),
    getForCA: vi.fn().mockResolvedValue({ data: [] }),
  },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
}))

beforeAll(() => {
  global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
})
afterEach(cleanup)

const t = (key) => key

function renderForm(onSubmit) {
  render(
    <IssueCertificateForm cas={[{ id: 1, descr: 'Test CA', subject: 'CN=Test CA', has_private_key: true }]}
      onSubmit={onSubmit} onCancel={() => {}} t={t} />)
  choose(LABEL.ca, '1')
  type(LABEL.cn, 'host.example.test')
  openAdvanced()
}

const usageBox = (name) => within(screen.getByRole('group', { name: `${P}keyUsage` })).getByLabelText(new RegExp(`^${name}`))

describe('IssueCertificateForm key usage', () => {
  it('sends nothing while no bit is ticked', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderForm(onSubmit)
    const body = await reviewAndIssue(onSubmit)
    expect(body).not.toHaveProperty('key_usage')
  })

  it('sends the ticked bits in RFC order and shows them in Review', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderForm(onSubmit)
    fireEvent.click(usageBox('keyAgreement'))
    fireEvent.click(usageBox('digitalSignature'))
    const review = await toReview()
    const row = review.querySelector('[data-row="keyUsage"]')
    expect(row?.textContent).toContain('digitalSignature')
    expect(row?.textContent).toContain('keyAgreement')
    expect(review.dataset.fields.split(' ')).toContain('key_usage')
    fireEvent.click(screen.getByTestId('issue-submit'))
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalled())
    expect(onSubmit.mock.calls[0][0].key_usage).toEqual(['digitalSignature', 'keyAgreement'])
  })

  it('refuses encipherOnly without keyAgreement before the Review step', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderForm(onSubmit)
    fireEvent.click(usageBox('encipherOnly'))
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`${P}toReview`) }))
    expect(await screen.findByText(`${P}keyUsageNeedsAgreement`)).toBeTruthy()
    expect(screen.queryByTestId('issue-review')).toBeNull()
  })

  it('offers no CA bit', () => {
    renderForm(vi.fn())
    const group = screen.getByRole('group', { name: `${P}keyUsage` })
    expect(within(group).queryByLabelText(/keyCertSign|cRLSign/)).toBeNull()
    expect(within(group).getAllByRole('checkbox')).toHaveLength(7)
  })
})
