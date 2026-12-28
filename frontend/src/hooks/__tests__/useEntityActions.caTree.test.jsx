/** Deleting a CA (#490): one that issued opens the dialog of the tree, one that did not keeps the plain question. */
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const notify = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn(),
}))
const svc = vi.hoisted(() => ({ cas: { delete: vi.fn(), deleteTreePreview: vi.fn(), keptRevocations: vi.fn(), deleteTree: vi.fn(), export: vi.fn() } }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => notify,
  useMobile: () => ({ isMobile: false, isTablet: false }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: [] }) }))
vi.mock('../../services', () => ({
  certificatesService: { delete: vi.fn() },
  casService: svc.cas,
  userCertificatesService: { delete: vi.fn() },
  truststoreService: { delete: vi.fn() },
}))

import { ActionsHarness } from '../../test/ActionsHarness'

const CA = { id: 9, common_name: 'Lab Root', type: 'root', has_private_key: true }
const rights = (scopes) => ({ canWrite: () => false, canDelete: (r) => r === 'cas', hasPermission: (s) => scopes.includes(s) })
const BOTH = rights(['delete:cas', 'delete:certificates'])
const clickDelete = () => fireEvent.click(screen.getByRole('button', { name: 'common.delete' }))

beforeEach(() => {
  vi.clearAllMocks()
  notify.showConfirm.mockResolvedValue(false)
})

describe('deleting a CA', () => {
  it('opens the dialog of the tree for a CA that issued, without the plain question', async () => {
    svc.cas.deleteTreePreview.mockResolvedValue({ data: { id: 9, name: 'Lab Root', sub_cas: 1, certificates: 3, blockers: [] } })
    render(<ActionsHarness type="ca" entity={CA} permissions={BOTH} />)
    clickDelete()
    expect(await screen.findByTestId('ca-delete-tree-dialog')).toBeInTheDocument()
    fireEvent.click(screen.getByTestId('ca-delete-tree-option'))
    expect(screen.queryByTestId('ca-delete-tree-hsm')).toBeNull()
    expect(svc.cas.deleteTreePreview).toHaveBeenCalledWith(9)
    expect(notify.showConfirm).not.toHaveBeenCalled()
  })

  it('keeps the plain question for a CA that issued nothing', async () => {
    svc.cas.deleteTreePreview.mockResolvedValue({ data: { id: 9, name: 'Lab Root', sub_cas: 0, certificates: 0, blockers: [] } })
    render(<ActionsHarness type="ca" entity={CA} permissions={BOTH} />)
    clickDelete()
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(notify.showConfirm.mock.calls[0][0]).toBe('confirmDelete.effect.ca')
    expect(screen.queryByTestId('ca-delete-tree-dialog')).toBeNull()
  })

  it('says that the key of a CA in an HSM stays there, alone or with its tree', async () => {
    svc.cas.deleteTreePreview.mockResolvedValue({ data: { id: 9, name: 'Lab Root', sub_cas: 0, certificates: 0, blockers: [] } })
    const { unmount } = render(<ActionsHarness type="ca" entity={{ ...CA, uses_hsm: true }} permissions={BOTH} />)
    clickDelete()
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(notify.showConfirm.mock.calls[0][0]).toBe('confirmDelete.effect.caHsm')
    unmount()
    svc.cas.deleteTreePreview.mockResolvedValue({ data: { id: 9, name: 'Lab Root', sub_cas: 1, certificates: 0, blockers: [] } })
    render(<ActionsHarness type="ca" entity={{ ...CA, uses_hsm: true }} permissions={BOTH} />)
    clickDelete()
    fireEvent.click(await screen.findByTestId('ca-delete-tree-option'))
    expect(screen.getByTestId('ca-delete-tree-hsm')).toHaveTextContent('confirmDelete.hsmKeysStay')
  })

  it('asks nothing of the tree without delete:certificates, and keeps the plain question', async () => {
    render(<ActionsHarness type="ca" entity={CA} permissions={rights(['delete:cas'])} />)
    clickDelete()
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(svc.cas.deleteTreePreview).not.toHaveBeenCalled()
  })

  it('says how many revocations stay for the return of the CA, with or without the tree right', async () => {
    svc.cas.deleteTreePreview.mockResolvedValue({ data: { id: 9, name: 'Lab Root', sub_cas: 0, certificates: 0, kept_revocations: 2, blockers: [] } })
    const { unmount } = render(<ActionsHarness type="ca" entity={CA} permissions={BOTH} />)
    clickDelete()
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(notify.showConfirm.mock.calls[0][0]).toBe('confirmDelete.effect.ca confirmDelete.keptRevocations')
    expect(svc.cas.keptRevocations).not.toHaveBeenCalled()
    unmount()
    notify.showConfirm.mockClear()
    svc.cas.keptRevocations.mockResolvedValue(1)
    render(<ActionsHarness type="ca" entity={CA} permissions={rights(['delete:cas'])} />)
    clickDelete()
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(svc.cas.keptRevocations).toHaveBeenCalledWith([9])
    expect(notify.showConfirm.mock.calls[0][0]).toBe('confirmDelete.effect.ca confirmDelete.keptRevocations')
  })

  it('still asks when the count cannot be read', async () => {
    svc.cas.keptRevocations.mockRejectedValue(new Error('down'))
    render(<ActionsHarness type="ca" entity={CA} permissions={rights(['delete:cas'])} />)
    clickDelete()
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(notify.showConfirm.mock.calls[0][0]).toBe('confirmDelete.effect.ca')
  })
})
