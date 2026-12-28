import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

const mocks = vi.hoisted(() => ({
  getKeyCertificates: vi.fn(), revokeKeyCertificates: vi.fn(), downloadPreviousCertificate: vi.fn(), getAll: vi.fn(),
  showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (vars?.issuer ? `${key}:${vars.issuer}` : key) }),
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({
    showSuccess: mocks.showSuccess, showError: mocks.showError, showWarning: mocks.showWarning, showConfirm: mocks.showConfirm,
  }),
}))
vi.mock('../../../services', () => ({ casService: mocks, certificatesService: {} }))
vi.mock('../../../lib/utils', async (orig) => ({ ...(await orig()), downloadBlob: vi.fn() }))

import { LeftValidNotice, ReplacedCertificatesSection } from '../KeyCertificatesSection'
import { RevokeDialog } from '../../../pages/certificates/dialogs/RevokeDialog'

const entry = (id, over = {}) => ({
  fingerprint_sha256: id, kind: 'cross', serial_number: '17', issuer: `CN=${id}`, valid_to: '2030-01-01T00:00:00Z',
  action: 'revoke', revoked: false, expired: false, ...over,
})
const OLD = entry('old', { kind: 'previous' })
const HELD = entry('held')
const OUTSIDE = entry('outside', { action: 'at_issuer' })

beforeEach(() => {
  vi.clearAllMocks()
  mocks.getKeyCertificates.mockResolvedValue({ data: [OLD, HELD, OUTSIDE, entry('gone', { revoked: true })] })
  mocks.revokeKeyCertificates.mockResolvedValue({ data: { key_certificates: { still_valid: [OUTSIDE] } } })
  mocks.getAll.mockResolvedValue({ data: [] })
})

describe('the certificates of the key in the revocation of a CA', () => {
  const open = async () => {
    const onConfirm = vi.fn()
    render(<RevokeDialog open caCertificate allowHold={false} onClose={() => {}} onConfirm={onConfirm}
      certificate={{ id: 9, name: 'Sub' }} keyCertificatesOf={{ id: 9 }} />)
    await screen.findByTestId('key-certificates')
    return { onConfirm, boxes: () => screen.getAllByRole('checkbox').map((b) => b.checked) }
  }
  const choose = (reason) => fireEvent.change(screen.getByTestId('revoke-reason'), { target: { value: reason } })
  const confirm = () => fireEvent.click(screen.getByText('revocation.confirm'))

  it('ticks those UCM can revoke for a compromise only, and names where to revoke the others', async () => {
    const { onConfirm, boxes } = await open()
    expect(boxes()).toEqual([false, false])
    expect(screen.getByText('cas.keyCerts.action.at_issuer:outside')).toBeInTheDocument()
    choose('superseded')
    expect(boxes()).toEqual([false, false])
    for (const reason of ['keyCompromise', 'cACompromise']) {
      choose(reason)
      expect(boxes()).toEqual([true, true])
    }
    confirm()
    // Untouched, the rule is the server's: one added meanwhile falls too
    expect(onConfirm).toHaveBeenCalledWith('cACompromise', {})
  })

  it('sends the choice made', async () => {
    const { onConfirm, boxes } = await open()
    choose('keyCompromise')
    fireEvent.click(screen.getAllByRole('checkbox')[0])
    expect(boxes()).toEqual([false, true])
    confirm()
    expect(onConfirm).toHaveBeenCalledWith('keyCompromise', { certificates: ['held'] })
  })

  it('forgets a choice made under another reason', async () => {
    const { onConfirm, boxes } = await open()
    fireEvent.click(screen.getAllByRole('checkbox')[0])
    fireEvent.click(screen.getAllByRole('checkbox')[0])
    expect(boxes()).toEqual([false, false])
    choose('keyCompromise')
    expect(boxes()).toEqual([true, true])
    confirm()
    expect(onConfirm).toHaveBeenCalledWith('keyCompromise', {})
  })

  it('waits for the list before anything is revoked, and says when it cannot be read', async () => {
    let fail
    mocks.getKeyCertificates.mockReturnValue(new Promise((_, reject) => { fail = reject }))
    render(<RevokeDialog open caCertificate onClose={() => {}} onConfirm={() => {}} certificate={{ id: 9 }} keyCertificatesOf={{ id: 9 }} />)
    expect(screen.getByText('revocation.confirm')).toBeDisabled()
    fail(new Error('down'))
    expect(await screen.findByTestId('key-certificates-unknown')).toBeInTheDocument()
    expect(screen.getByText('revocation.confirm')).not.toBeDisabled()
  })
})

describe('LeftValidNotice', () => {
  it('names what is still accepted and revokes what is ticked', async () => {
    const onChanged = vi.fn()
    render(<LeftValidNotice ca={{ id: 9, revoke_reason: 'keyCompromise' }} canWrite onChanged={onChanged} />)
    const notice = await screen.findByTestId('key-certificates-left')
    for (const id of ['old', 'held', 'outside']) expect(notice).toHaveTextContent(id)
    expect(notice).not.toHaveTextContent('gone')
    fireEvent.click(within(notice).getByText('cas.keyCerts.revokeThem'))
    await waitFor(() => expect(screen.getAllByRole('checkbox').map((b) => b.checked)).toEqual([true, true]))
    fireEvent.click(screen.getAllByRole('checkbox')[1])
    fireEvent.click(screen.getByText('revocation.confirm'))
    await waitFor(() => expect(mocks.revokeKeyCertificates).toHaveBeenCalledWith(9, { certificates: ['old'], reason: 'keyCompromise' }))
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
    expect(mocks.showWarning).toHaveBeenCalledWith('cas.keyCerts.left')
  })

  it('shows nothing when nothing is left, and no action when none can be revoked here', async () => {
    mocks.getKeyCertificates.mockResolvedValue({ data: [] })
    const { container, unmount } = render(<LeftValidNotice ca={{ id: 9 }} canWrite />)
    await waitFor(() => expect(mocks.getKeyCertificates).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
    unmount()
    mocks.getKeyCertificates.mockResolvedValue({ data: [OUTSIDE] })
    render(<LeftValidNotice ca={{ id: 9 }} canWrite />)
    await screen.findByTestId('key-certificates-left')
    expect(screen.queryByText('cas.keyCerts.revokeThem')).toBeNull()
  })
})

describe('ReplacedCertificatesSection', () => {
  const replaced = (id, over = {}) => ({
    id, serial_number: '5', reason: 'csr_renewal', replaced_at: '2026-11-28T10:00:00Z', valid_to: '2030-01-01T00:00:00Z',
    fingerprint_sha256: `fp${id}`, revoked: false, expired: false, issuer_held: true, ...over,
  })

  it('lists each with its state, to download', async () => {
    mocks.downloadPreviousCertificate.mockResolvedValue(new Blob(['pem']))
    render(<ReplacedCertificatesSection ca={{ id: 7, previous_certificates: [replaced(3), replaced(4, { revoked: true }), replaced(5, { expired: true }),
      replaced(6, { issuer_held: false })] }} canWrite />)
    const section = screen.getByTestId('replaced-certificates')
    expect(within(section).getAllByText('cas.replaced.state.valid')).toHaveLength(2)
    expect(section).toHaveTextContent('cas.replaced.state.revoked')
    expect(section).toHaveTextContent('cas.replaced.state.expired')
    // Only a valid one of an issuer held here is revoked from UCM
    expect(within(section).getAllByText('common.revoke')).toHaveLength(1)
    fireEvent.click(screen.getAllByLabelText('export.title')[0])
    await waitFor(() => expect(mocks.downloadPreviousCertificate).toHaveBeenCalledWith(7, 3))
  })

  it('revokes one by its fingerprint', async () => {
    render(<ReplacedCertificatesSection ca={{ id: 7, previous_certificates: [replaced(3)] }} canWrite />)
    fireEvent.click(screen.getByText('common.revoke'))
    fireEvent.change(screen.getByTestId('revoke-reason'), { target: { value: 'superseded' } })
    fireEvent.click(screen.getByText('revocation.confirm'))
    await waitFor(() => expect(mocks.revokeKeyCertificates).toHaveBeenCalledWith(7, { certificates: ['fp3'], reason: 'superseded' }))
  })

  it('gives a reader the list without the revocation, and nothing when there is none', () => {
    const { unmount } = render(<ReplacedCertificatesSection ca={{ id: 7, previous_certificates: [replaced(3)] }} />)
    expect(screen.queryByText('common.revoke')).toBeNull()
    unmount()
    const { container } = render(<ReplacedCertificatesSection ca={{ id: 7 }} />)
    expect(container).toBeEmptyDOMElement()
  })
})
