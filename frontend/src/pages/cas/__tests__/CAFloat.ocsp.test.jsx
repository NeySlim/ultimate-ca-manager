/**
 * The OCSP state of a CA window comes from /ocsp/status, a global route (read:certificates on
 * every CA): an account holding read:certificates on some CAs only is not sent to it (#464).
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, waitFor } from '@testing-library/react'

const m = vi.hoisted(() => ({ auth: {}, ocsp: vi.fn(), cas: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => m.auth }))
vi.mock('../../../hooks', async () => {
  const permission = await vi.importActual('../../../hooks/usePermission')
  return { usePermission: permission.usePermission }
})
vi.mock('../../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
vi.mock('../../../services', () => ({
  casService: { getAll: (...a) => m.cas(...a) },
  crlService: { getOcspStatus: (...a) => m.ocsp(...a) },
}))
vi.mock('../CASide', () => ({ CASide: () => <p>side</p> }))
vi.mock('../useCrossLinks', () => ({ useCrossLinks: () => ({}) }))
vi.mock('../../certificates/IssueCertificateDialog', () => ({ IssueCertificateDialog: () => null }))

import CAFloat from '../CAFloat'

beforeEach(() => {
  m.ocsp.mockReset().mockResolvedValue({ data: { enabled: true } })
  m.cas.mockReset().mockResolvedValue({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }] })
})

describe('the OCSP state of a CA window', () => {
  it('is read by a holder of read:certificates on every CA', async () => {
    m.auth = { permissions: ['read:cas', 'read:certificates'], caScopes: {} }
    render(<CAFloat ids={['3']} idPrefix="t" />)
    await waitFor(() => expect(m.ocsp).toHaveBeenCalled())
  })

  it('is not asked by a holder limited to some CAs, whom the global route refuses', async () => {
    m.auth = { permissions: ['read:cas'], caScopes: { 'read:certificates': [3] } }
    render(<CAFloat ids={['3']} idPrefix="t" />)
    await waitFor(() => expect(m.cas).toHaveBeenCalled())
    expect(m.ocsp).not.toHaveBeenCalled()
  })
})
