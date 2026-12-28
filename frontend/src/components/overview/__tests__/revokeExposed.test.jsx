/** « Revoke it instead », in the renewal opened from the overview: the revocation opens there, for an exposed key. */
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', async () => {
  const { enI18n } = await import('../../../test/enT')
  return { useTranslation: () => enI18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }
})
const says = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn() }))
vi.mock('../../../contexts', () => ({ useNotification: () => says, useMobile: () => ({ isMobile: false, isTablet: false }) }))
vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: ['*'] }) }))
const nav = vi.hoisted(() => vi.fn())
vi.mock('react-router', async (orig) => ({ ...(await orig()), useNavigate: () => nav }))

import { QueueCard } from '..'
import { OverviewContext } from '../shared'
import { casService, certificatesService, overviewService } from '../../../services'

const CERT = { id: 21, common_name: 'app.example.com', serial_number: '42', caref: null, status: 'valid', revoked: false,
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2099-01-01T00:00:00Z', key_type: 'EC-P256', previous_versions: { total: 0, valid: 0 },
  old_certificate_default: { old_certificate: 'after_deployment', deployment: 'no_deployment', held_by: null } }
const revokeInstead = async () => {
  fireEvent.click(await screen.findByRole('button', { name: 'Renew app' }))
  fireEvent.click(await screen.findByText('Revoke it instead', {}, { timeout: 5000 }))
  return screen.findByTestId('revoke-reason', {}, { timeout: 5000 })
}

beforeEach(() => {
  vi.clearAllMocks()
  overviewService.getQueue = vi.fn().mockResolvedValue({ data: { items: [{ kind: 'manual_renewal_due', tier: 'warning', id: 21, label: 'app',
    due_at: '2026-12-31T00:00:00Z', href_hint: '/certificates?item=21' }], total: 1, counts: { manual_renewal_due: 1 } } })
  overviewService.peekQueue = vi.fn()
  casService.getAll = vi.fn().mockResolvedValue({ data: [] })
  certificatesService.getById = vi.fn().mockResolvedValue({ data: CERT })
  certificatesService.revoke = vi.fn().mockResolvedValue({ data: { previous_revoked: [], previous_not_revoked: [],
    same_key_certificates: { certificates: [{ id: 30, name: 'twin' }], others: false } } })
  render(<MemoryRouter><OverviewContext.Provider value={{ notify: says }}><QueueCard /></OverviewContext.Provider></MemoryRouter>)
})

describe('an exposed key, from the overview', () => {
  it('opens the revocation with its reason, each time it is asked', async () => {
    expect(await revokeInstead()).toHaveValue('keyCompromise')
    expect(screen.queryByTestId('issue-dialog')).toBeNull()
    fireEvent.click(document.querySelector('[data-testid="revoke-dialog"] .modal-actions [data-action="close-modal"]'))
    await waitFor(() => expect(screen.queryByTestId('revoke-dialog')).toBeNull())
    expect(await revokeInstead()).toHaveValue('keyCompromise')
    fireEvent.click(document.querySelector('[data-confirm-revoke]'))
    await waitFor(() => expect(certificatesService.revoke).toHaveBeenCalledWith(21, 'keyCompromise', undefined))
    await waitFor(() => expect(says.showWarning).toHaveBeenCalledWith('Other certificates still valid use this key: twin (#30). Revoke them too.', 0))
    expect(nav).not.toHaveBeenCalled()
  })
})
