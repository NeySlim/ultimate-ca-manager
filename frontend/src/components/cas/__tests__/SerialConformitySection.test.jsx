import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const mocks = vi.hoisted(() => ({
  previewReissue: vi.fn(), reissueSameKey: vi.fn(), downloadPreviousCertificate: vi.fn(),
  showSuccess: vi.fn(), showError: vi.fn(),
}))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key, o) => (key === 'bulk.andMore' ? `${key} ${o.count}` : key) }) }))
vi.mock('../../../contexts/NotificationContext', () => ({
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError }),
}))
vi.mock('../../../services', () => ({
  casService: {
    previewReissue: mocks.previewReissue, reissueSameKey: mocks.reissueSameKey,
    downloadPreviousCertificate: mocks.downloadPreviousCertificate,
  },
}))

import { SerialConformitySection } from '../SerialConformitySection'

const ISSUE = { code: 'serial_non_positive', reference: 'RFC 5280 §4.1.2.2', serial: '-5' }
const ROOT = { id: 7, has_private_key: true, conformity_issues: [{ ...ISSUE, action: 'reissue_same_key' }] }
const CHILD = { id: 8, has_private_key: true, conformity_issues: [{ ...ISSUE, action: 'reissue_by_parent' }] }
const PREVIEW = { data: { eligible: true, old_serial: '-5', valid_to: '2030-01-01T00:00:00+00:00', issued_certificates: 3, aki_serial_bound: 0 } }

describe('SerialConformitySection', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows nothing for a conforming CA', () => {
    const { container } = render(<SerialConformitySection ca={{ id: 1, conformity_issues: [] }} canWrite />)
    expect(container.textContent).toBe('')
  })

  it('names the rule and reissues a root with the remaining validity', async () => {
    mocks.previewReissue.mockResolvedValue(PREVIEW)
    mocks.reissueSameKey.mockResolvedValue({ data: { id: 7, conformity_issues: [] } })
    const onChanged = vi.fn()
    render(<SerialConformitySection ca={ROOT} canWrite onChanged={onChanged} />)
    expect(screen.getByTestId('serial-conformity').textContent).toContain('cas.serial.notice')
    fireEvent.click(screen.getByText('cas.serial.reissue'))
    await waitFor(() => expect(mocks.previewReissue).toHaveBeenCalledWith(7))
    await screen.findByText('cas.serial.issuedCount')
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(mocks.reissueSameKey).toHaveBeenCalledWith(7, {}))
    expect(onChanged).toHaveBeenCalledWith({ id: 7, conformity_issues: [] })
    expect(mocks.showSuccess).toHaveBeenCalledWith('cas.serial.done')
  })

  it('names the signature hash the reissue takes', async () => {
    mocks.previewReissue.mockResolvedValue({ data: { ...PREVIEW.data, signature_hash: 'sha384' } })
    render(<SerialConformitySection ca={ROOT} canWrite onChanged={vi.fn()} />)
    fireEvent.click(screen.getByText('cas.serial.reissue'))
    expect((await screen.findByTestId('serial-signature-hash')).textContent).toContain('cas.serial.signatureHash')
  })

  it('says before the reissue when keeping the remaining validity is refused', async () => {
    mocks.previewReissue.mockResolvedValue({ data: { ...PREVIEW.data, remaining_validity_refused: 'Policy "cap" allows at most 100 days' } })
    render(<SerialConformitySection ca={ROOT} canWrite onChanged={vi.fn()} />)
    fireEvent.click(screen.getByText('cas.serial.reissue'))
    expect((await screen.findByTestId('serial-keep-refused')).textContent).toContain('at most 100 days')
    fireEvent.click(screen.getByTestId('serial-validity-days'))
    expect(screen.queryByTestId('serial-keep-refused')).toBeNull()
  })

  it('sends a chosen validity in days', async () => {
    mocks.previewReissue.mockResolvedValue(PREVIEW)
    mocks.reissueSameKey.mockResolvedValue({ data: { id: 7 } })
    render(<SerialConformitySection ca={ROOT} canWrite onChanged={vi.fn()} />)
    fireEvent.click(screen.getByText('cas.serial.reissue'))
    await screen.findByText('cas.serial.issuedCount')
    fireEvent.click(screen.getByTestId('serial-validity-days'))
    fireEvent.change(screen.getByLabelText('cas.serial.days'), { target: { value: '3650' } })
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(mocks.reissueSameKey).toHaveBeenCalledWith(7, { validity_days: 3650 }))
  })

  it('asks for a confirmation when issued certificates name the old serial', async () => {
    mocks.previewReissue.mockResolvedValue({ data: { ...PREVIEW.data, aki_serial_bound: 2 } })
    mocks.reissueSameKey.mockResolvedValue({ data: { id: 7 } })
    render(<SerialConformitySection ca={ROOT} canWrite onChanged={vi.fn()} />)
    fireEvent.click(screen.getByText('cas.serial.reissue'))
    await screen.findByText('cas.serial.akiWarning')
    const submit = screen.getAllByText('cas.serial.reissue').at(-1).closest('button')
    expect(submit).toBeDisabled()
    fireEvent.click(screen.getByTestId('serial-aki-check'))
    expect(submit).not.toBeDisabled()
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(mocks.reissueSameKey).toHaveBeenCalledWith(7, { acknowledge_aki: true }))
  })

  it('names what cites the old serial, each a link that closes the dialog (#527)', async () => {
    mocks.previewReissue.mockResolvedValue({ data: { ...PREVIEW.data, aki_serial_bound: 9, aki_serial_bound_items: [
      { kind: 'cross_certificate', id: 4, name: 'Other root' }, { kind: 'ca', id: 5, name: 'Sub CA' },
      ...[11, 12, 13, 14].map((id) => ({ kind: 'certificate', id, name: `host${id}.example` }))] } })
    render(<MemoryRouter><SerialConformitySection ca={ROOT} canWrite onChanged={vi.fn()} /></MemoryRouter>)
    fireEvent.click(screen.getByText('cas.serial.reissue'))
    const list = await screen.findByTestId('serial-aki-list')
    expect([...list.querySelectorAll('li')].map((li) => li.textContent)).toEqual([
      'Other rootcas.serial.crossCertificate', 'Sub CAcommon.ca', 'host11.example', 'host12.example', 'host13.example'])
    expect(list).toHaveTextContent('bulk.andMore 3')
    fireEvent.click(list.querySelector('[data-action="records-more"]'))
    expect(list.querySelectorAll('li')).toHaveLength(6)
    expect(screen.getByText('Other root')).toHaveAttribute('href', '/cas?authority=4')
    expect(screen.getByText('host11.example')).toHaveAttribute('href', '/certificates/11')
    fireEvent.click(screen.getByText('host11.example'))
    expect(screen.queryByTestId('serial-reissue-dialog')).toBeNull()
  })

  it('sends an intermediate back to its parent, with no action', () => {
    render(<SerialConformitySection ca={CHILD} canWrite />)
    expect(screen.getByTestId('serial-conformity').textContent).toContain('cas.serial.noticeByParent')
    expect(screen.queryByText('cas.serial.reissue')).toBeNull()
  })

  it('offers no action to a reader nor without the key', () => {
    const { unmount } = render(<SerialConformitySection ca={ROOT} />)
    expect(screen.queryByText('cas.serial.reissue')).toBeNull()
    unmount()
    render(<SerialConformitySection ca={{ ...ROOT, has_private_key: false }} canWrite />)
    expect(screen.queryByText('cas.serial.reissue')).toBeNull()
    expect(screen.getByTestId('serial-conformity').textContent).toContain('cas.serial.noticeNoKey')
  })

  it('offers no reissue for a certificate the library refuses', () => {
    const ca = { id: 9, has_private_key: true, conformity_issues: [{ ...ISSUE, action: null }, { code: 'certificate_unreadable', action: null }] }
    render(<SerialConformitySection ca={ca} canWrite />)
    expect(screen.getByTestId('certificate-unreadable')).toBeInTheDocument()
    expect(screen.queryByText('cas.serial.reissue')).toBeNull()
    expect(screen.getByTestId('serial-conformity').textContent).not.toContain('cas.serial.noticeRoot')
  })

  it('says when the certificate cannot be read', () => {
    render(<SerialConformitySection ca={{ id: 9, conformity_issues: [{ code: 'certificate_unreadable' }] }} />)
    expect(screen.getByTestId('certificate-unreadable')).toBeInTheDocument()
  })

  it('lists the previous certificates for download', async () => {
    mocks.downloadPreviousCertificate.mockResolvedValue(new Blob(['pem']))
    const ca = { id: 7, conformity_issues: [], previous_certificates: [{ id: 3, serial_number: '-5', replaced_at: '2026-11-28T10:00:00Z' }] }
    render(<SerialConformitySection ca={ca} />)
    fireEvent.click(screen.getByTestId('previous-certificate-3'))
    await waitFor(() => expect(mocks.downloadPreviousCertificate).toHaveBeenCalledWith(7, 3))
  })
})
