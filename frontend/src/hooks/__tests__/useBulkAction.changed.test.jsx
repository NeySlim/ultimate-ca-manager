/**
 * #486: the data-changed a bulk action announces names the other member of a hybrid pair the server
 * revoked or renewed with the selection, so its dock reads it again too.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'

const warned = vi.hoisted(() => vi.fn())
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../useWebSocket', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: warned, showInfo: vi.fn() }),
}))
vi.mock('../../services', () => ({
  casService: {}, certificatesService: { getById: vi.fn() }, csrsService: {}, templatesService: {}, usersService: {},
}))
vi.mock('../../pages/certificates/dialogs/RevokeDialog', () => ({ RevokeDialog: () => null }))
vi.mock('../../components/bulk/BulkDialogs', () => ({ BulkConfirmDialog: () => null, BulkReportDialog: () => null }))

import { useBulkAction } from '../useBulkAction'

const ITEMS = [
  { id: 1, cn: 'pair', related_certificate_id: 2 },
  { id: 2, cn: 'pair', related_certificate_id: 1 },
  { id: 3, cn: 'alone', related_certificate_id: null },
]
const lookup = (id) => ITEMS.find((item) => item.id === id)

describe('useBulkAction data-changed', () => {
  let seen
  const listen = (e) => seen.push(e.detail)
  beforeEach(() => { seen = []; window.addEventListener('ucm:data-changed', listen) })
  afterEach(() => window.removeEventListener('ucm:data-changed', listen))

  const run = async (action, data, choice) => {
    const { result } = renderHook(() => useBulkAction({ type: 'certificates', nameOf: (i) => i.cn, lookup }))
    await act(() => result.current.execute(action, [ITEMS[0], ITEMS[2]], async () => ({ data }), choice))
    return seen.at(-1)
  }

  it('names the other member revoked with the selection', async () => {
    const detail = await run('revoke', { success: [1, 3], failed: [] }, { revokeRelated: true })
    expect(detail).toMatchObject({ type: 'certificate', action: 'revoke' })
    expect([...detail.ids].sort()).toEqual([1, 2, 3])
  })

  it('names the other member renewed with the selection', async () => {
    const detail = await run('renew', { success: [1], failed: [] })
    expect([...detail.ids].sort()).toEqual([1, 2])
  })

  it('warns of the revocations of the selection no client learns of', async () => {
    warned.mockClear()
    await run('revoke', { success: [1, 3], failed: [], unpublished: [{ status: 'pending', cause: 'ca_offline', ids: [1, 3] }] })
    expect(warned).toHaveBeenCalledTimes(1)
    expect(warned.mock.calls[0][0].split('\n')).toEqual(['revocation.publication.bulk', 'revocation.bulkRelatedRevoked'])
  })

  it('warns of what stays valid on a compromised key', async () => {
    warned.mockClear()
    await run('revoke', { success: [1, 3], failed: [], same_key_certificates: { certificates: [{ id: 9, name: 'twin' }], others: false },
      unpublished: [{ status: 'pending', cause: 'ca_offline', ids: [1] }] })
    // One message, which stays: raised apart, the later would cover it
    expect(warned).toHaveBeenCalledTimes(1)
    expect(warned).toHaveBeenCalledWith(expect.stringMatching(/^revocation\.sameKey\n(.*\n)?revocation\.publication\.bulk/), 0)
  })

  it('leaves out a member kept out of the revocation or one the server did not revoke', async () => {
    expect((await run('revoke', { success: [1], failed: [] }, { revokeRelated: false })).ids).toEqual([1])
    expect((await run('revoke', { success: [1], failed: [], related_not_revoked: [2] }, { revokeRelated: true })).ids).toEqual([1])
  })
})
