/**
 * The external CRL upload says in its toast how many managed CAs the CRL revoked or put on hold
 * (#494), and a CA on hold says why it cannot issue.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { issueBlockReason } from '../caTree'

const t = (key, opts) => (opts && 'revoked' in opts ? `${key} ${opts.revoked}/${opts.held}` : key)
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn() }))
vi.mock('../../../contexts', () => ({ useNotification: () => notify }))
const uploadCrl = vi.hoisted(() => vi.fn())
vi.mock('../../../services', () => ({ casService: { uploadCrl: (...a) => uploadCrl(...a) } }))

import { UploadCRLModal } from '../UploadCRLModal'

async function submit(response) {
  uploadCrl.mockResolvedValueOnce(response)
  render(<UploadCRLModal open ca={{ id: 4, descr: 'Offline root' }} onClose={() => {}} />)
  fireEvent.change(screen.getByLabelText('cas.uploadCrlPaste'), { target: { value: '-----BEGIN X509 CRL-----' } })
  fireEvent.submit(screen.getByLabelText('cas.uploadCrlPaste').closest('form'))
  await waitFor(() => expect(notify.showSuccess).toHaveBeenCalled())
  return notify.showSuccess.mock.calls[0][0]
}

describe('UploadCRLModal toast', () => {
  beforeEach(() => { notify.showSuccess.mockReset(); uploadCrl.mockReset() })

  it('counts the CAs the CRL revoked and put on hold', async () => {
    expect(await submit({ data: { revoked_cas: 2, held_cas: 1 } })).toBe('cas.crlInstalledCas 2/1')
  })

  it('keeps the plain message when the CRL lists no managed CA', async () => {
    expect(await submit({ data: { revoked_cas: 0, held_cas: 0 } })).toBe('cas.crlInstalled')
  })
})

describe('UploadCRLModal and a CRL that lacks revocations', () => {
  const missing = {
    count: 7, fingerprint: 'f1',
    items: [1, 2, 3, 4, 5, 6, 7].map((i) => ({ kind: i === 2 ? 'unknown' : 'certificate', id: i, name: i === 2 ? null : `host-${i}`, serial_number: `0${i}`, revoked_at: '2026-12-01T00:00:00Z', reason: 'keyCompromise' })),
  }
  const refusal = () => Object.assign(new Error('lacks'), { status: 409, data: { details: { missing_revocations: missing } } })
  const open = () => {
    render(<UploadCRLModal open ca={{ id: 4, descr: 'Offline root' }} onClose={() => {}} />)
    fireEvent.change(screen.getByLabelText('cas.uploadCrlPaste'), { target: { value: 'PEM' } })
    fireEvent.submit(screen.getByLabelText('cas.uploadCrlPaste').closest('form'))
  }
  beforeEach(() => { Object.values(notify).forEach((f) => f.mockReset()); uploadCrl.mockReset() })

  it('names them and installs nothing until it is confirmed', async () => {
    uploadCrl.mockRejectedValueOnce(refusal())
    open()
    const dialog = await screen.findByTestId('upload-crl-missing')
    expect(dialog).toHaveTextContent('cas.crlLacks')
    expect(dialog).toHaveTextContent('host-1')
    expect(dialog).toHaveTextContent('cas.crlLacksUnknown')
    expect(dialog).toHaveTextContent('bulk.andMore')
    expect(dialog).not.toHaveTextContent('host-6')
    expect(uploadCrl).toHaveBeenCalledTimes(1)
    expect(uploadCrl.mock.calls[0][1].confirmMissing).toBeUndefined()
    expect(notify.showError).not.toHaveBeenCalled()

    uploadCrl.mockResolvedValueOnce({ data: { missing_count: 7 } })
    fireEvent.click(screen.getByRole('button', { name: 'cas.crlInstallAnyway' }))
    await waitFor(() => expect(notify.showWarning).toHaveBeenCalledWith('cas.crlInstalledIncomplete'))
    expect(uploadCrl.mock.calls[1]).toEqual([4, expect.objectContaining({ pemContent: 'PEM', confirmMissing: 'f1' })])
    expect(notify.showSuccess).not.toHaveBeenCalled()
  })

  it('says the revocations lost with an earlier CRL that could not be read', async () => {
    uploadCrl.mockResolvedValueOnce({ data: { unreadable_crls: 1 } })
    open()
    await waitFor(() => expect(notify.showWarning).toHaveBeenCalledWith('cas.crlInstalledUnreadable'))
    expect(notify.showSuccess).toHaveBeenCalledWith('cas.crlInstalled')
  })

  it('goes back to the choice of the CRL, whose next upload is not confirmed in advance', async () => {
    uploadCrl.mockRejectedValueOnce(refusal())
    open()
    await screen.findByTestId('upload-crl-missing')
    fireEvent.click(screen.getByRole('button', { name: 'common.back' }))
    uploadCrl.mockResolvedValueOnce({ data: {} })
    fireEvent.submit(screen.getByLabelText('cas.uploadCrlPaste').closest('form'))
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('cas.crlInstalled'))
    expect(uploadCrl.mock.calls[1][1].confirmMissing).toBeUndefined()
  })
})

describe('issueBlockReason', () => {
  it('names the hold before the revocation it is shown as', () => {
    expect(issueBlockReason({ status: 'Revoked', revoked: true, on_hold: true, revoke_reason: 'certificateHold' }, t))
      .toBe('cas.side.blocked.onHold')
    expect(issueBlockReason({ status: 'Revoked', revoked: true, on_hold: false }, t)).toBe('cas.side.blocked.revoked')
  })

  it('says a CA above is on hold rather than revoked', () => {
    expect(issueBlockReason({ status: 'Active', revoked_in_chain: true, on_hold_in_chain: true }, t))
      .toBe('cas.side.blocked.chainOnHold')
    expect(issueBlockReason({ status: 'Active', revoked_in_chain: true, on_hold_in_chain: false }, t))
      .toBe('cas.side.blocked.chainRevoked')
  })
})
