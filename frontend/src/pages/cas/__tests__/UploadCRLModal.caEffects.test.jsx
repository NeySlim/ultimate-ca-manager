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
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn() }))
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
