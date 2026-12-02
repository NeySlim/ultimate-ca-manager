/**
 * An approver whose write:approvals holds on some CAs only (#464): a request of a CA of that scope
 * shows its decision, one of another CA it may read does not, in the queue and in the dock.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within, configure } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

configure({ asyncUtilTimeout: 5000 })

const stable = vi.hoisted(() => ({
  i18n: null,
  notify: { showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {} },
  auth: {},
}))
vi.mock('react-i18next', () => ({ useTranslation: () => stable.i18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }))
import { frI18n } from '../../components/work/__tests__/frI18n'
stable.i18n = frI18n

vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: false, isTablet: false, screenWidth: 1600, sidebarOpen: true, setSidebarOpen: () => {} }),
  useInspector: () => ({ openEntity: vi.fn(), activeKey: null }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => stable.auth }))
vi.mock('../../hooks', async () => {
  const permission = await vi.importActual('../../hooks/usePermission')
  return { usePermission: permission.usePermission }
})
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
const api = vi.hoisted(() => ({ list: vi.fn(), approve: vi.fn(), reject: vi.fn(), getById: vi.fn(), getStats: vi.fn() }))
vi.mock('../../services', () => ({ approvalsService: api, casService: { getAll: async () => ({ data: [{ id: 4, common_name: 'CA 4' }, { id: 7, common_name: 'CA 7' }] }) } }))

import ApprovalsPage from '../ApprovalsPage'

const HOUR = 3600000
const at = (h) => new Date(Date.now() + h * HOUR).toISOString()
const req = (id, cn, caId) => ({
  id, request_type: 'csr', status: 'pending', requester_username: 'desk', policy_name: 'TLS',
  created_at: at(-20), expires_at: at(28), approvals: [], required_approvals: 1, request_summary: { cn, ca_id: caId },
})

beforeEach(() => {
  vi.clearAllMocks()
  stable.auth = { permissions: [], caScopes: { 'read:approvals': [4, 7], 'write:approvals': [4], 'read:cas': [4, 7] } }
  api.list.mockImplementation(async () => ({ data: [req(118, 'mine.example.com', 4), req(121, 'theirs.example.com', 7)] }))
  api.getById.mockImplementation(async (id) => ({ data: id === 121 ? req(121, 'theirs.example.com', 7) : req(118, 'mine.example.com', 4) }))
})

describe('the approvals of an approver limited to some CAs', () => {
  it('offers a decision on the requests of its CAs only', async () => {
    render(<MemoryRouter><ApprovalsPage /></MemoryRouter>)
    await screen.findByText('CSR à signer : theirs.example.com')
    expect(screen.getByRole('button', { name: 'Approuver CSR à signer : mine.example.com' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approuver CSR à signer : theirs.example.com' })).toBeNull()
  })

  it('the dock decides a request of its CAs, not one of another CA', async () => {
    render(<MemoryRouter><ApprovalsPage /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'CSR à signer : theirs.example.com' }))
    let dock = await screen.findByRole('complementary', { name: 'Détail : Approbations' })
    expect(within(dock).getByRole('heading', { level: 2, name: 'CSR à signer : theirs.example.com' })).toBeInTheDocument()
    expect(within(dock).queryByRole('button', { name: /^Approuver/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'CSR à signer : mine.example.com' }))
    dock = await screen.findByRole('complementary', { name: 'Détail : Approbations' })
    expect(await within(dock).findByRole('button', { name: 'Approuver CSR à signer : mine.example.com' })).toBeInTheDocument()
  })

  it('the server\'s decision_rights win over the CA the request\'s summary names', async () => {
    const allowed = { approve: null, reject: null }
    const outside = { approve: 'not_in_scope', reject: 'not_in_scope' }
    // The summary's raw ids disagree with the request's own CA, which the server judged
    api.list.mockImplementation(async () => ({ data: [
      { ...req(118, 'mine.example.com', 7), decision_rights: allowed },
      { ...req(121, 'theirs.example.com', 4), decision_rights: outside },
    ] }))
    render(<MemoryRouter><ApprovalsPage /></MemoryRouter>)
    await screen.findByText('CSR à signer : theirs.example.com')
    expect(screen.getByRole('button', { name: 'Approuver CSR à signer : mine.example.com' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approuver CSR à signer : theirs.example.com' })).toBeNull()
    expect(screen.queryByText('approvals.work.cannot.not_in_scope')).toBeNull()
  })
})
