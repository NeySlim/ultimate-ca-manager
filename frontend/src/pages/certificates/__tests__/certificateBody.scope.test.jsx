/**
 * A certificate seen by an account whose rights hold on some CAs only (#464): its actions follow
 * the rights held on ITS CA, found from its caref when the API names no ca_id; a link to a
 * certificate the server does not show (404) says it no longer exists.
 */
import { render, renderHook, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { apiContract } from '../../../test/apiContract'

const authState = vi.hoisted(() => ({ value: {} }))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn(), showInfo: vi.fn() }))
const certs = vi.hoisted(() => ({ getById: vi.fn(), delete: vi.fn(), export: vi.fn() }))
const cas = vi.hoisted(() => ({ getAll: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o && typeof o === 'object' ? `${key} ${JSON.stringify(o)}` : key), i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => notify,
  useMobile: () => ({ isMobile: false, isTablet: false }),
  useInspector: () => ({ closeEntity: () => {}, setEntityData: () => {}, openEntity: () => {} }),
}))
vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => authState.value }))
vi.mock('../../../services', () => ({
  certificatesService: certs,
  casService: { ...cas, getById: vi.fn(), delete: vi.fn(), export: vi.fn() },
  userCertificatesService: { getById: vi.fn(), delete: vi.fn(), export: vi.fn() },
  truststoreService: { getById: vi.fn(), delete: vi.fn() },
}))

import { renderCertificateBody } from '../../../test/certificateBody'
import { ActionsHarness } from '../../../test/ActionsHarness'
import { useOpenCa } from '../inspector/useOpenCa'

const SESSION = apiContract('auth_verify_scoped')
// read:certificates on CAs 3 and 5, write:certificates on CA 3 only
const CERT = { id: 4, common_name: 'web.example.com', status: 'valid', has_private_key: true, revoked: false }
const READ_CAS = [{ id: 3, refid: 'r3', descr: 'CA 3' }, { id: 5, refid: 'r5', descr: 'CA 5' }]
const shown = () => screen.queryAllByRole('button').map((b) => b.textContent || b.getAttribute('aria-label'))

beforeEach(() => {
  vi.clearAllMocks()
  authState.value = { permissions: SESSION.permissions, caScopes: SESSION.ca_scopes }
  cas.getAll.mockResolvedValue({ data: READ_CAS })
})

describe('the actions of a certificate follow the rights on its CA', () => {
  it('a certificate of a CA written to: renew, revoke and rename are offered', async () => {
    render(<ActionsHarness type="certificate" entity={{ ...CERT, ca_id: 3 }} />)
    await waitFor(() => expect(shown()).toEqual(expect.arrayContaining(['common.renew', 'common.revoke', 'certificates.rename'])))
    expect(shown()).not.toContain('common.delete')
  })

  it('a certificate of a CA only read: export and lint, nothing that writes', async () => {
    render(<ActionsHarness type="certificate" entity={{ ...CERT, ca_id: 5 }} />)
    await waitFor(() => expect(shown()).toContain('export.title'))
    expect(shown()).not.toContain('common.renew')
    expect(shown()).not.toContain('common.revoke')
    expect(shown()).not.toContain('certificates.rename')
  })

  it('without ca_id, its CA is found by its caref among the CAs it may read', async () => {
    render(<ActionsHarness type="certificate" entity={{ ...CERT, caref: 'r3' }} />)
    await waitFor(() => expect(shown()).toContain('common.revoke'))
    expect(cas.getAll).toHaveBeenCalledWith({ for: 'read:certificates', reuse: true })
  })

  it('an account writing on every CA needs no CA list', async () => {
    authState.value = { permissions: ['read:certificates', 'write:certificates'], caScopes: {} }
    render(<ActionsHarness type="certificate" entity={{ ...CERT, caref: 'r9' }} />)
    await waitFor(() => expect(shown()).toContain('common.revoke'))
    expect(cas.getAll).not.toHaveBeenCalled()
  })
})

describe('a link to a certificate the server does not show', () => {
  it('says the item no longer exists', async () => {
    certs.getById.mockRejectedValue(Object.assign(new Error('Certificate not found'), { status: 404 }))
    renderCertificateBody(41)
    expect(await screen.findByText('overview.link.gone {"id":41}')).toBeInTheDocument()
    expect(screen.queryByText('inspector.loadFailed')).toBeNull()
  })

  it('another failure keeps its own message', async () => {
    certs.getById.mockRejectedValue(Object.assign(new Error('boom'), { status: 500 }))
    renderCertificateBody(42)
    expect(await screen.findByText('inspector.loadFailed')).toBeInTheDocument()
  })
})

describe('a CA of the chain', () => {
  it('opens on read:cas held on some CAs, and not without it', () => {
    authState.value = { permissions: [], caScopes: { 'read:cas': [3] } }
    expect(renderHook(() => useOpenCa(CERT, () => {})).result.current).toBeTypeOf('function')
    authState.value = { permissions: [], caScopes: { 'read:certificates': [3] } }
    expect(renderHook(() => useOpenCa(CERT, () => {})).result.current).toBeNull()
  })
})
