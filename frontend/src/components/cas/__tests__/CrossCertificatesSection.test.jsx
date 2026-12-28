import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { sanitizeDownloadName } from '../../../lib/filename'

const mocks = vi.hoisted(() => ({
  getCrossCertificates: vi.fn(),
  attachCrossCertificate: vi.fn(),
  setCrossCertificateServed: vi.fn(),
  detachCrossCertificate: vi.fn(),
  exportCrossCertificate: vi.fn(),
  revokeCrossCertificate: vi.fn(),
  crossSign: vi.fn(),
  getAll: vi.fn(),
  showSuccess: vi.fn(),
  showError: vi.fn(),
  showWarning: vi.fn(),
  showConfirm: vi.fn(),
  downloadBlob: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (key === 'cas.level.option' ? `${vars.name} (${vars.kind})` : vars?.level ? `${key}:${vars.level}` : vars?.issuer ? `${key}:${vars.issuer}` : vars?.count !== undefined ? `${key}:${vars.count}` : key) }),
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({
    showSuccess: mocks.showSuccess, showError: mocks.showError,
    showWarning: mocks.showWarning, showConfirm: mocks.showConfirm,
  }),
}))
vi.mock('../../../services', () => ({ casService: mocks }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ canAny: () => true }) }))
vi.mock('../../../lib/utils', async (orig) => ({ ...(await orig()), downloadBlob: mocks.downloadBlob }))

import { CrossCertificatesSection } from '../CrossCertificatesSection'

const ca = { id: 9, name: 'Root B', common_name: 'Root B' }
const row = (over = {}) => ({
  id: 3, ca_id: 9, issuer: 'CN=Root A,O=Acme', valid_from: '2026-01-01T00:00:00Z',
  valid_to: '2030-01-01T00:00:00Z', served: false, revoked: false, expired: false, not_yet_valid: false, ...over,
})

describe('CrossCertificatesSection', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getCrossCertificates.mockResolvedValue({ data: [row()] })
    mocks.showConfirm.mockResolvedValue(true)
    mocks.setCrossCertificateServed.mockResolvedValue({ data: row({ served: true }) })
    mocks.detachCrossCertificate.mockResolvedValue({})
    mocks.attachCrossCertificate.mockResolvedValue({ data: { warnings: ['name constraints'] } })
    mocks.crossSign.mockResolvedValue({ data: { warnings: [] } })
  })

  it('lists the rows with their issuer and state', async () => {
    mocks.getCrossCertificates.mockResolvedValue({ data: [row({ served: true }), row({ id: 4, revoked: true })] })
    render(<CrossCertificatesSection ca={ca} canWrite />)
    expect(await screen.findAllByText('crossCerts.issuedBy:Root A')).toHaveLength(2)
    expect(screen.getByText('crossCerts.served')).toBeInTheDocument()
    expect(screen.getByText('crossCerts.state.revoked')).toBeInTheDocument()
  })

  it('shows nothing to a reader when there is none', async () => {
    mocks.getCrossCertificates.mockResolvedValue({ data: [] })
    const { container } = render(<CrossCertificatesSection ca={ca} canWrite={false} />)
    await waitFor(() => expect(mocks.getCrossCertificates).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('serves a cross-certificate, and refuses to serve a revoked one', async () => {
    mocks.getCrossCertificates.mockResolvedValue({ data: [row(), row({ id: 4, revoked: true })] })
    render(<CrossCertificatesSection ca={ca} canWrite />)
    const buttons = await screen.findAllByText('crossCerts.serve')
    expect(buttons[1].closest('button')).toBeDisabled()
    fireEvent.click(buttons[0])
    await waitFor(() => expect(mocks.setCrossCertificateServed).toHaveBeenCalledWith(9, 3, true))
  })

  it('asks before detaching one no client accepts any more', async () => {
    mocks.getCrossCertificates.mockResolvedValue({ data: [row({ expired: true })] })
    render(<CrossCertificatesSection ca={ca} canWrite />)
    await screen.findByText('crossCerts.issuedBy:Root A')
    mocks.showConfirm.mockResolvedValueOnce(false)
    fireEvent.click(screen.getByLabelText('crossCerts.detach'))
    await waitFor(() => expect(mocks.showConfirm).toHaveBeenCalledTimes(1))
    expect(mocks.detachCrossCertificate).not.toHaveBeenCalled()
    fireEvent.click(screen.getByLabelText('crossCerts.detach'))
    await waitFor(() => expect(mocks.detachCrossCertificate).toHaveBeenCalledWith(9, 3))
  })

  it('says that detaching one still valid changes nothing for the clients, and offers to revoke it', async () => {
    mocks.getCrossCertificates.mockResolvedValue({ data: [row({ issuer_held: true, issuer_caref: 'a' })] })
    mocks.getAll.mockResolvedValue({ data: [{ refid: 'a', has_private_key: true }] })
    mocks.revokeCrossCertificate.mockResolvedValue({ data: { warnings: ['crl late'] } })
    render(<CrossCertificatesSection ca={ca} canWrite />)
    fireEvent.click(await screen.findByLabelText('crossCerts.detach'))
    const dialog = screen.getByTestId('cross-detach-dialog')
    expect(dialog).toHaveTextContent('crossCerts.detachStillValid:Root A')
    expect(dialog).toHaveTextContent('crossCerts.detachRevokeFirst')
    expect(mocks.detachCrossCertificate).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByText('common.revoke'))
    fireEvent.change(screen.getByTestId('revoke-reason'), { target: { value: 'keyCompromise' } })
    fireEvent.click(screen.getByText('revocation.confirm'))
    await waitFor(() => expect(mocks.revokeCrossCertificate).toHaveBeenCalledWith(9, 3, { reason: 'keyCompromise' }))
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith('crl late'))
    expect(mocks.detachCrossCertificate).not.toHaveBeenCalled()
  })

  it('detaches it all the same when asked to, and names the outside issuer that can revoke it', async () => {
    render(<CrossCertificatesSection ca={ca} canWrite />)
    fireEvent.click(await screen.findByLabelText('crossCerts.detach'))
    expect(screen.getByTestId('cross-detach-dialog')).toHaveTextContent('crossCerts.detachRevokeOutside:Root A')
    expect(screen.queryByText('common.revoke')).toBeNull()
    fireEvent.click(screen.getByText('crossCerts.detachOnly'))
    await waitFor(() => expect(mocks.detachCrossCertificate).toHaveBeenCalledWith(9, 3))
  })

  it('offers to revoke only one still valid whose issuer UCM holds, to a writer', async () => {
    mocks.getCrossCertificates.mockResolvedValue({ data: [row({ issuer_held: true }), row({ id: 4, issuer_held: true, revoked: true }),
      row({ id: 5, issuer_held: true, expired: true }), row({ id: 6 })] })
    const { unmount } = render(<CrossCertificatesSection ca={ca} canWrite />)
    expect(await screen.findAllByText('common.revoke')).toHaveLength(1)
    unmount()
    render(<CrossCertificatesSection ca={ca} canWrite={false} />)
    await screen.findAllByText('crossCerts.issuedBy:Root A')
    expect(screen.queryByText('common.revoke')).toBeNull()
  })

  it('says that the revocation awaits its approval', async () => {
    mocks.getCrossCertificates.mockResolvedValue({ data: [row({ issuer_held: true })] })
    mocks.revokeCrossCertificate.mockResolvedValue({ data: { approval_required: true, policy_name: 'four eyes' } })
    render(<CrossCertificatesSection ca={ca} canWrite />)
    fireEvent.click(await screen.findByText('common.revoke'))
    fireEvent.click(screen.getByText('revocation.confirm'))
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith('cas.revocationApprovalRequired'))
    expect(mocks.showSuccess).not.toHaveBeenCalled()
  })

  it('exports the certificate as PEM', async () => {
    mocks.exportCrossCertificate.mockResolvedValue(new Blob(['x']))
    render(<CrossCertificatesSection ca={ca} canWrite={false} />)
    fireEvent.click(await screen.findByLabelText('export.title'))
    await waitFor(() => expect(mocks.exportCrossCertificate).toHaveBeenCalledWith(9, 3, 'pem'))
    expect(mocks.downloadBlob).toHaveBeenCalled()
  })

  it('keeps the -cross-<id> suffix in the file name of a very long CA name', async () => {
    mocks.exportCrossCertificate.mockResolvedValue(new Blob(['x']))
    render(<CrossCertificatesSection ca={{ ...ca, name: 'r'.repeat(200) }} canWrite={false} />)
    fireEvent.click(await screen.findByLabelText('export.title'))
    await waitFor(() => expect(mocks.downloadBlob).toHaveBeenCalled())
    const name = mocks.downloadBlob.mock.calls.at(-1)[1]
    expect(name.endsWith('-cross-3.pem')).toBe(true)
    // downloadBlob sanitizes again: nothing may change, or the suffix is clipped there
    expect(sanitizeDownloadName(name)).toBe(name)
  })

  it('hides the write actions from a reader', async () => {
    render(<CrossCertificatesSection ca={ca} canWrite={false} />)
    await screen.findByText('crossCerts.issuedBy:Root A')
    expect(screen.queryByLabelText('crossCerts.detach')).toBeNull()
    expect(screen.queryByText('crossCerts.sign')).toBeNull()
  })

  it('attaches a pasted certificate and relays the warnings', async () => {
    render(<CrossCertificatesSection ca={ca} canWrite />)
    fireEvent.click(await screen.findByText('crossCerts.attach'))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(dialog.querySelector('textarea'), { target: { value: ' -----BEGIN CERTIFICATE-----\nAA\n-----END CERTIFICATE----- ' } })
    fireEvent.click(dialog.querySelector('input[type=checkbox]'))
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(mocks.attachCrossCertificate).toHaveBeenCalledWith(
      9, '-----BEGIN CERTIFICATE-----\nAA\n-----END CERTIFICATE-----', { served: true }))
    expect(mocks.showWarning).toHaveBeenCalledWith('name constraints')
  })

  it('cross-signs with a CA held in UCM that can sign', async () => {
    mocks.getAll.mockResolvedValue({ data: [
      { id: 1, name: 'Root A', status: 'Active', has_private_key: true, crt: 'x' },
      { id: 2, name: 'Keyless', status: 'Active', has_private_key: false, crt: 'x' },
      { id: 9, name: 'Root B', status: 'Active', has_private_key: true, crt: 'x' },
    ] })
    render(<CrossCertificatesSection ca={ca} canWrite />)
    fireEvent.click(await screen.findByText('crossCerts.sign'))
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(dialog.querySelectorAll('option')).toHaveLength(2))
    expect(dialog.textContent).not.toContain('Keyless')
    fireEvent.change(dialog.querySelector('select'), { target: { value: '1' } })
    fireEvent.change(dialog.querySelector('#cross-sign-days'), { target: { value: '90' } })
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(mocks.crossSign).toHaveBeenCalledWith(
      1, { subjectCaId: 9, validityDays: 90, pathLength: undefined }))
  })

  it('lists the violations of a cross-certification the mode refuses, not one English line', async () => {
    mocks.getAll.mockResolvedValue({ data: [{ id: 1, name: 'Root A', status: 'Active', has_private_key: true, crt: 'x' }] })
    mocks.crossSign.mockRejectedValue(Object.assign(new Error('Refused by the CA/Browser Forum mode'), {
      status: 400, data: { type: 'urn:ucm:problem:cabf-refused', details: { br_version: '2.3.2', violations: [
        { section: '7.1.2.2', code: 'cabf.cross_subject_not_in_mode', message: 'Root B is not in the mode', params: { ca: 'Root B' } }] } },
    }))
    render(<CrossCertificatesSection ca={ca} canWrite />)
    fireEvent.click(await screen.findByText('crossCerts.sign'))
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(dialog.querySelectorAll('option')).toHaveLength(2))
    fireEvent.change(dialog.querySelector('select'), { target: { value: '1' } })
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(mocks.showConfirm).toHaveBeenCalled())
    expect(mocks.showError).not.toHaveBeenCalled()
  })

  it('says how many CAs cannot sign the cross-certificate, a CA under a revoked one included (#426)', async () => {
    mocks.getAll.mockResolvedValue({ data: [
      { id: 1, name: 'Root A', status: 'Active', has_private_key: true },
      { id: 2, name: 'Keyless', status: 'Active', has_private_key: false, certificate_only: true },
      { id: 3, name: 'Under revoked', status: 'Active', has_private_key: true, revoked_in_chain: true },
      { id: 9, name: 'Root B', status: 'Active', has_private_key: true },
    ] })
    render(<CrossCertificatesSection ca={ca} canWrite />)
    fireEvent.click(await screen.findByText('crossCerts.sign'))
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(dialog.textContent).toContain('cas.notListedForSigning:2'))
    expect(dialog.textContent).not.toContain('Under revoked')
  })

  it('keeps the level of a descendant of the CA being signed', async () => {
    const base = { status: 'Active', has_private_key: true, crt: 'x' }
    mocks.getAll.mockResolvedValue({ data: [
      { ...base, id: 1, refid: 'r', name: 'Root', is_root: true, type: 'root' },
      { ...base, id: 2, refid: 'm', name: 'Mid', is_root: false, type: 'intermediate', parent_id: 1, caref: 'r' },
      { ...base, id: 3, refid: 'l', name: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, caref: 'm' },
    ] })
    render(<CrossCertificatesSection ca={{ id: 2, name: 'Mid' }} canWrite />)
    fireEvent.click(await screen.findByText('crossCerts.sign'))
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(dialog.querySelectorAll('option')).toHaveLength(3))
    expect(dialog.textContent).toContain('Leaf (cas.level.intermediateN:3)')
  })
})
