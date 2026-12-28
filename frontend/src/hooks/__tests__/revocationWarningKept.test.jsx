/**
 * The server's events of a revocation the user just asked for raise no message over its answer, and the
 * warnings of that answer make one message; the reloads those events announce still go through.
 */
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const says = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn() }))
const socket = vi.hoisted(() => new Map())
vi.mock('react-i18next', async () => {
  const { enI18n } = await import('../../test/enT')
  return { useTranslation: () => enI18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }
})
vi.mock('socket.io-client', () => ({
  io: () => ({ on: (n, h) => socket.set(n, h), io: { on: () => {} }, emit: () => {}, disconnect: () => {}, connect: () => {}, connected: false, active: true }),
}))
vi.mock('../../contexts', () => ({
  useNotification: () => says, useMobile: () => ({ isMobile: false, isTablet: false }),
  useAuth: () => ({ isAuthenticated: true, permissions: ['*'] }),
}))
vi.mock('../../contexts/NotificationContext', () => ({ useNotification: () => says }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ isAuthenticated: true, permissions: ['*'] }) }))
vi.mock('../../components/CertificateLintModal', () => ({ CertificateLintModal: () => null }))
vi.mock('../useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))

import { ActionsHarness } from '../../test/ActionsHarness'
import { approvalsService, casService, certificatesService } from '../../services'
import { useApprovalDecision } from '../../pages/approvals/useApprovalDecision'
import { useBulkAction } from '../useBulkAction'
import { EventType, WebSocketProvider } from '../useWebSocket'

const CERT = { id: 21, common_name: 'app.example.com', caref: null, status: 'valid', revoked: false, valid_to: '2030-01-01T00:00:00Z' }
const ALLOW = { canWrite: () => true, canDelete: () => true, hasPermission: () => true }
const pending = (cause) => ({ status: 'pending', cause })
const revokedEvent = () => socket.get('event')({ type: EventType.CERTIFICATE_REVOKED, data: { cn: 'app.example.com' } })
const nothingOfTheEvent = () => {
  for (const say of Object.values(says)) for (const [message] of say.mock.calls) expect(String(message)).not.toMatch(/revoked: ?app/i)
}

beforeEach(() => {
  vi.clearAllMocks()
  socket.clear()
  casService.getAll = vi.fn().mockResolvedValue({ data: [] })
  certificatesService.getById = vi.fn().mockResolvedValue({ data: CERT })
})

describe('the event of a revocation just asked for', () => {
  it('says nothing over the answer of the record', async () => {
    certificatesService.revoke = vi.fn().mockImplementation(async () => {
      revokedEvent()
      return { data: { revocation_publication: pending('ca_offline'), related_not_revoked: 9 } }
    })
    render(<WebSocketProvider><ActionsHarness entity={CERT} permissions={ALLOW} afterMutation="refresh" /></WebSocketProvider>)
    fireEvent.click(screen.getByText('Revoke'))
    await screen.findByTestId('revoke-dialog')
    fireEvent.click(document.querySelector('[data-confirm-revoke]'))
    await waitFor(() => expect(says.showWarning).toHaveBeenCalled())
    nothingOfTheEvent()
    expect(says.showWarning).toHaveBeenCalledTimes(1)
    expect(says.showWarning.mock.calls[0][0].split('\n')).toHaveLength(2)
    expect(says.showSuccess).not.toHaveBeenCalled()
  })

  it('says nothing over the answer of a selection, whose warnings make one message', async () => {
    const send = async () => ({ data: { success: [1, 2, 3], unpublished: [
      { status: 'pending', cause: 'ca_offline', ids: [1, 2] }, { status: 'pending', cause: 'crl_never_published', ids: [3] }] } })
    const { result } = renderHook(() => useBulkAction({ type: 'certificates', nameOf: (c) => c.common_name }), { wrapper: WebSocketProvider })
    const now = Date.now()
    // A batch longer than the first silence: the last events come just after the answer
    const clock = vi.spyOn(Date, 'now').mockReturnValueOnce(now - 60000).mockImplementation(() => now)
    await act(() => result.current.execute('revoke', [1, 2, 3].map((id) => ({ ...CERT, id })), send))
    revokedEvent()
    clock.mockRestore()
    nothingOfTheEvent()
    expect(says.showWarning).toHaveBeenCalledTimes(1)
    const [message, duration] = says.showWarning.mock.calls[0]
    expect(message.split('\n')).toHaveLength(2)
    expect(duration).toBe(10000)
  })

  it('says a notice once, with every certificate it is about, and nothing of the events met on the way', async () => {
    const send = async () => {
      revokedEvent()
      return { data: { success: [1, 2], notices: [{ id: 1, notices: ['Shortened.'] }, { id: 2, notices: ['Shortened.'] }] } }
    }
    const { result } = renderHook(() => useBulkAction({ type: 'certificates', nameOf: (c) => c.common_name }), { wrapper: WebSocketProvider })
    await act(() => result.current.execute('renew', [1, 2].map((id) => ({ ...CERT, id })), send))
    expect(says.showWarning.mock.calls).toEqual([['#1, #2: Shortened.']])
  })

  it('says nothing over the answer of an approval, and still reloads what it changed', async () => {
    const reloaded = vi.fn()
    window.addEventListener('ucm:data-changed', reloaded)
    approvalsService.approve = vi.fn().mockImplementation(async () => {
      revokedEvent()
      socket.get('event')({ type: EventType.CA_UPDATED, data: { name: 'Sub' } })
      return { data: { certificate_issued: true, certificate: { id: 21, revoked: true, revocation_publication: pending('ca_offline') } } }
    })
    const Decision = () => {
      const { open, dialog } = useApprovalDecision()
      return <><button type="button" onClick={() => open('approve', [{ id: 5, request_type: 'revocation' }])}>decide</button>{dialog}</>
    }
    render(<WebSocketProvider><Decision /></WebSocketProvider>)
    fireEvent.click(screen.getByText('decide'))
    const button = () => document.querySelector('.modal-actions .primary')
    await waitFor(() => expect(button()).toBeEnabled())
    fireEvent.click(button())
    await waitFor(() => expect(says.showWarning).toHaveBeenCalledTimes(1))
    nothingOfTheEvent()
    await waitFor(() => expect(reloaded.mock.calls.map(([e]) => e.detail.type)).toContain('ca'))
    window.removeEventListener('ucm:data-changed', reloaded)
  })
})
