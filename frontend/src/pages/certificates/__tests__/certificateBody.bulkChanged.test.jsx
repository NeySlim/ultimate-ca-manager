/**
 * #486: a bulk action from the list changes certificates the dock may hold. The dock closes a
 * certificate the bulk deleted and reads again one it revoked or renewed; another certificate stays.
 */
import { act, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn(), showInfo: vi.fn() }))
const certs = vi.hoisted(() => ({ getById: vi.fn(), delete: vi.fn(), export: vi.fn() }))
const inspector = vi.hoisted(() => ({ closeEntity: vi.fn(), setEntityData: vi.fn(), openEntity: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => notify,
  useMobile: () => ({ isMobile: false, isTablet: false }),
  useInspector: () => inspector,
}))
vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: ['*'], caScopes: {} }) }))
vi.mock('../../../services', () => ({
  certificatesService: certs,
  casService: { getAll: vi.fn().mockResolvedValue({ data: [] }), getById: vi.fn(), delete: vi.fn(), export: vi.fn() },
  userCertificatesService: { getById: vi.fn(), delete: vi.fn(), export: vi.fn() },
  truststoreService: { getById: vi.fn(), delete: vi.fn() },
}))

import { renderCertificateBody } from '../../../test/certificateBody'

const CERT = { id: 4, common_name: 'web.example.com', cn: 'web.example.com', status: 'valid', revoked: false }
// The reads of the dock's own panels, once they stop
const settled = async () => {
  let n = -1
  while (n !== certs.getById.mock.calls.length) {
    n = certs.getById.mock.calls.length
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
  }
  return n
}
const changed = (detail) => act(() => { window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail })) })

beforeEach(() => {
  vi.clearAllMocks()
  certs.getById.mockResolvedValue({ data: CERT })
})

describe('the dock after a bulk action on the list', () => {
  it('reads a revoked or renewed certificate again', async () => {
    renderCertificateBody(4)
    await screen.findAllByText('web.example.com')
    const reads = await settled()
    certs.getById.mockResolvedValue({ data: { ...CERT, status: 'revoked', revoked: true } })
    changed({ type: 'certificate', action: 'revoke', ids: [4] })
    await waitFor(() => expect(certs.getById).toHaveBeenCalledTimes(reads + 1))
    await waitFor(() => expect(inspector.setEntityData).toHaveBeenLastCalledWith('certificate:4', expect.objectContaining({ revoked: true })))
    changed({ type: 'certificate', action: 'renew', ids: [4] })
    await waitFor(() => expect(certs.getById).toHaveBeenCalledTimes(reads + 2))
  })

  it('closes a deleted certificate', async () => {
    renderCertificateBody(4)
    await screen.findAllByText('web.example.com')
    changed({ type: 'certificate', action: 'delete', ids: [4] })
    expect(inspector.closeEntity).toHaveBeenCalledWith('certificate:4')
  })

  it('leaves a certificate the bulk did not touch', async () => {
    renderCertificateBody(4)
    await screen.findAllByText('web.example.com')
    const reads = await settled()
    changed({ type: 'certificate', action: 'delete', ids: [5] })
    changed({ type: 'ca', action: 'delete', ids: [4] })
    expect(inspector.closeEntity).not.toHaveBeenCalled()
    expect(certs.getById).toHaveBeenCalledTimes(reads)
  })
})
