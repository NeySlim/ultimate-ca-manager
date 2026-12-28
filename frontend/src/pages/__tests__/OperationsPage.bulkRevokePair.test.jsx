/**
 * Bulk revocation of hybrid pair members (RFC 9763): the dialog asks whether to
 * revoke the other members too, ticked by default, only for a pair the server
 * would act on, and reports the other members revoked or renewed outside the
 * selection (the server's answer lists the selection only).
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && typeof opts.count === 'number'
      ? `${key}:${opts.count}${opts.ids ? `:${opts.ids}` : ''}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

// 1 and 2 form a pair, 3 stands alone, 4 names 1 one way, 5 names the revoked 6,
// 7 names 8, which is not listed and is read on demand
const mocks = vi.hoisted(() => ({
  bulkRevoke: vi.fn(), bulkRenew: vi.fn(), bulkDeleteUsers: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn(), getById: vi.fn(),
  selection: [1],
  certs: [
    { id: 1, cn: 'pair.example.com', related_certificate_id: 2 },
    { id: 2, cn: 'pair.example.com', related_certificate_id: 1 },
    { id: 3, cn: 'web.example.com', related_certificate_id: null },
    { id: 4, cn: 'pair.example.com', related_certificate_id: 1 },
    { id: 5, cn: 'old.example.com', related_certificate_id: 6 },
    { id: 6, cn: 'old.example.com', related_certificate_id: 5, revoked: true },
    { id: 7, cn: 'far.example.com', related_certificate_id: 8 },
    { id: 9, cn: 'old2.example.com', related_certificate_id: 10 },
    { id: 10, cn: 'old2.example.com', related_certificate_id: 9, archived: true },
  ],
}))

vi.mock('../../contexts', () => ({
  useNotification: () => ({
    showSuccess: vi.fn(), showError: vi.fn(), showInfo: mocks.showInfo, showWarning: mocks.showWarning,
    showConfirm: vi.fn().mockResolvedValue(false), showPrompt: vi.fn().mockResolvedValue(null),
  }),
  useMobile: () => ({
    isMobile: false, isTablet: false, isDesktop: true, isTouch: false,
    isLargeScreen: true, screenWidth: 1440, sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
  useInspector: () => ({
    openEntity: vi.fn(), closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
}))

vi.mock('../../hooks', () => ({
  usePermission: () => ({
    canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true,
    isAdmin: () => true,
  }),
}))

vi.mock('../../services', () => ({
  opnsenseService: { test: vi.fn(), import: vi.fn() },
  casService: { getAll: vi.fn().mockResolvedValue({ data: [] }), bulkDelete: vi.fn() },
  certificatesService: {
    getAll: vi.fn(() => Promise.resolve({ data: mocks.certs, meta: { total: 3 } })),
    bulkRevoke: (...args) => mocks.bulkRevoke(...args),
    bulkRenew: (...args) => mocks.bulkRenew(...args),
    getById: (...args) => mocks.getById(...args),
  },
  csrsService: { getAll: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }), bulkSign: vi.fn() },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  usersService: { getAll: vi.fn().mockResolvedValue({ data: [] }), bulkDelete: (...args) => mocks.bulkDeleteUsers(...args) },
}))

vi.mock('../../components/SmartImport', () => ({ SmartImportModal: () => null }))

// The list stands in for the Atelier table: one button ticks the records, the selection bar follows
vi.mock('../../components/atelier', async (orig) => ({
  ...(await orig()),
  TableView: ({ selection, batch }) => (
    <div>
      <button onClick={() => (mocks.selection).forEach((id) => selection.onToggle(id))}>select-certs</button>
      {batch}
    </div>
  ),
}))

import OperationsPage from '../OperationsPage'

const openBulk = async (action) => {
  render(<MemoryRouter><OperationsPage /></MemoryRouter>)
  fireEvent.click(await screen.findByRole('link', { name: 'operations.bulkActions' }))
  fireEvent.click(await screen.findByText('select-certs'))
  fireEvent.click(await screen.findByText(action))
  return screen.findByRole('dialog')
}
const confirm = (dialog, name = 'revocation.confirm') => fireEvent.click(within(dialog).getByRole('button', { name }))

describe('OperationsPage bulk revocation of hybrid pair members', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.setItem('ucm-ops-resource-type', 'certificates')
    mocks.selection = [1]
    mocks.bulkRevoke.mockResolvedValue({ data: { success: [1], failed: [] } })
    mocks.bulkRenew.mockResolvedValue({ data: { success: [1, 2], failed: [] } })
    mocks.getById.mockResolvedValue({ data: { id: 8, related_certificate_id: 7, revoked: false } })
  })

  it('revokes the other members unless unticked', async () => {
    const dialog = await openBulk('common.revoke')
    const box = within(dialog).getByLabelText('revocation.revokeRelatedBulk')
    expect(box).toBeChecked()
    fireEvent.click(box)
    confirm(dialog)
    await waitFor(() => expect(mocks.bulkRevoke).toHaveBeenCalled())
    const [ids, reason, options] = mocks.bulkRevoke.mock.calls[0]
    expect(ids).toEqual([1])
    expect(reason).toBe('unspecified')
    expect(options.revokeRelated).toBe(false)
    expect(options.relatedOf(1)).toBe(2)
  })

  it('sends the default answer when left ticked', async () => {
    const dialog = await openBulk('common.revoke')
    confirm(dialog)
    await waitFor(() => expect(mocks.bulkRevoke).toHaveBeenCalled())
    expect(mocks.bulkRevoke.mock.calls[0][2].revokeRelated).toBe(true)
  })

  it('asks nothing when no selected certificate belongs to a pair', async () => {
    mocks.selection = [3]
    const dialog = await openBulk('common.revoke')
    expect(within(dialog).queryByLabelText('revocation.revokeRelatedBulk')).toBeNull()
    confirm(dialog)
    await waitFor(() => expect(mocks.bulkRevoke).toHaveBeenCalled())
    expect(mocks.bulkRevoke.mock.calls[0][2]).not.toHaveProperty('revokeRelated')
  })

  // The server's answer names the selection only: { success: [1], failed: [] }
  it('reports the other members revoked outside the selection', async () => {
    const dialog = await openBulk('common.revoke')
    confirm(dialog)
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith('revocation.bulkRelatedRevoked:1'))
  })

  it('says which other members could not be revoked', async () => {
    mocks.bulkRevoke.mockResolvedValue({ data: { success: [1], failed: [], related_not_revoked: [2, 7] } })
    const dialog = await openBulk('common.revoke')
    confirm(dialog)
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith('revocation.bulkRelatedRevokeFailed:2:#2, #7'))
    expect(mocks.showWarning).not.toHaveBeenCalledWith(expect.stringMatching(/bulkRelatedRevoked/))
  })

  it('reports nothing more when the box is unticked', async () => {
    const dialog = await openBulk('common.revoke')
    fireEvent.click(within(dialog).getByLabelText('revocation.revokeRelatedBulk'))
    confirm(dialog)
    await waitFor(() => expect(mocks.bulkRevoke).toHaveBeenCalled())
    expect(mocks.showWarning).not.toHaveBeenCalledWith(expect.stringMatching(/bulkRelatedRevoked/))
  })

  it.each([
    ['names it one way', 4],
    ['is already revoked', 5],
    ['was superseded', 9],
  ])('asks nothing when the other certificate %s', async (_case, id) => {
    mocks.selection = [id]
    mocks.bulkRevoke.mockResolvedValue({ data: { success: [id], failed: [] } })
    const dialog = await openBulk('common.revoke')
    expect(within(dialog).queryByLabelText('revocation.revokeRelatedBulk')).toBeNull()
    confirm(dialog)
    await waitFor(() => expect(mocks.bulkRevoke).toHaveBeenCalled())
    expect(mocks.showWarning).not.toHaveBeenCalledWith(expect.stringMatching(/bulkRelatedRevoked/))
  })

  it('reads an unlisted other member before asking', async () => {
    mocks.selection = [7]
    mocks.bulkRevoke.mockResolvedValue({ data: { success: [7], failed: [] } })
    const dialog = await openBulk('common.revoke')
    expect(await within(dialog).findByLabelText('revocation.revokeRelatedBulk')).toBeChecked()
    expect(mocks.getById).toHaveBeenCalledWith(8)
    confirm(dialog)
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith('revocation.bulkRelatedRevoked:1'))
  })

  it('warns once for the certificates whose issuing CA was not told', async () => {
    mocks.selection = [3]
    mocks.bulkRevoke.mockResolvedValue({ data: {
      success: [3, 9, 10], failed: [], acme_local_only: [3, 9], msca_local_only: [10, 3] } })
    const dialog = await openBulk('common.revoke')
    confirm(dialog)
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith(
      'revocation.bulkRevokedLocallyOnly:3:#3, #9, #10'))
  })

  it('warns of nothing for ACME certificates put on hold: ACME has no hold', async () => {
    mocks.selection = [3]
    mocks.bulkRevoke.mockResolvedValue({ data: { success: [3, 9], failed: [], acme_local_only: [3, 9] } })
    const dialog = await openBulk('common.revoke')
    fireEvent.change(within(dialog).getByRole('combobox'), { target: { value: 'certificateHold' } })
    confirm(dialog)
    await waitFor(() => expect(mocks.bulkRevoke).toHaveBeenCalledWith([3], 'certificateHold', expect.anything()))
    expect(mocks.showWarning).not.toHaveBeenCalledWith(expect.stringMatching(/LocallyOnly/))
  })

  it('still warns of a Microsoft CA not told of a hold', async () => {
    mocks.selection = [3]
    mocks.bulkRevoke.mockResolvedValue({ data: {
      success: [3, 10], failed: [], acme_local_only: [3], msca_local_only: [10] } })
    const dialog = await openBulk('common.revoke')
    fireEvent.change(within(dialog).getByRole('combobox'), { target: { value: 'certificateHold' } })
    confirm(dialog)
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith(
      'revocation.bulkRevokedLocallyOnly:1:#10'))
  })

  it('warns of nothing when every issuing CA was told', async () => {
    mocks.selection = [3]
    mocks.bulkRevoke.mockResolvedValue({ data: { success: [3], failed: [] } })
    const dialog = await openBulk('common.revoke')
    confirm(dialog)
    await waitFor(() => expect(mocks.bulkRevoke).toHaveBeenCalled())
    expect(mocks.showWarning).not.toHaveBeenCalledWith(expect.stringMatching(/LocallyOnly/))
  })

  it('warns of the users\' certificates whose ACME CA was not told when they are deleted', async () => {
    localStorage.setItem('ucm-ops-resource-type', 'users')
    mocks.bulkDeleteUsers.mockResolvedValue({ data: { success: [1], failed: [], acme_local_only: [3, 9] } })
    const dialog = await openBulk('common.delete')
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.delete' }))
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith(
      'revocation.bulkRevokedLocallyOnly:2:#3, #9'))
  })

  it('reports the other members renewed outside the selection', async () => {
    mocks.bulkRenew.mockResolvedValue({ data: { success: [1], failed: [] } })
    const dialog = await openBulk('common.renew')
    confirm(dialog, 'common.renew')
    await waitFor(() => expect(mocks.showInfo).toHaveBeenCalledWith('certificates.hybrid.bulkRelatedRenewed:1'))
  })

  it('reports no renewal outside a selection holding both members', async () => {
    mocks.selection = [1, 2]
    const dialog = await openBulk('common.renew')
    confirm(dialog, 'common.renew')
    await waitFor(() => expect(mocks.bulkRenew).toHaveBeenCalled())
    expect(mocks.showInfo).not.toHaveBeenCalledWith(expect.stringMatching(/bulkRelatedRenewed/))
  })

  it('hands the pairs to the bulk renewal so a pair stays in one request', async () => {
    mocks.selection = [1, 2]
    const dialog = await openBulk('common.renew')
    confirm(dialog, 'common.renew')
    await waitFor(() => expect(mocks.bulkRenew).toHaveBeenCalled())
    const [ids, options] = mocks.bulkRenew.mock.calls[0]
    expect(ids).toEqual([1, 2])
    expect(options.relatedOf(2)).toBe(1)
  })

  it('shows the notices the server gave for each renewed certificate', async () => {
    mocks.selection = [3]
    mocks.bulkRenew.mockResolvedValue({ data: {
      success: [3], failed: [],
      notices: [{ id: 3, notices: ['Certificate 3 was renewed without its RelatedCertificate extension', 'Validity cut'] }] } })
    const dialog = await openBulk('common.renew')
    confirm(dialog, 'common.renew')
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledTimes(1))
    expect(mocks.showWarning.mock.calls[0][0].split('\n')).toEqual([
      '#3: Certificate 3 was renewed without its RelatedCertificate extension', '#3: Validity cut'])
  })

  it('shows no notice when the server gave none', async () => {
    mocks.selection = [3]
    mocks.bulkRenew.mockResolvedValue({ data: { success: [3], failed: [] } })
    const dialog = await openBulk('common.renew')
    confirm(dialog, 'common.renew')
    await waitFor(() => expect(mocks.bulkRenew).toHaveBeenCalled())
    expect(mocks.showWarning).not.toHaveBeenCalled()
  })
})
