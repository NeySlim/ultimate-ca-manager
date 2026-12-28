/** Deleting ticked CAs: a key an HSM holds is not destroyed, and the confirmation says so. */
import { act, render, renderHook, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../useWebSocket', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))
vi.mock('../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn() }) }))
const cas = vi.hoisted(() => ({}))
vi.mock('../../services', () => ({ casService: cas, certificatesService: {}, csrsService: {}, templatesService: {}, usersService: {} }))

import { useBulkAction } from '../useBulkAction'

const ask = (items) => {
  const { result } = renderHook(() => useBulkAction({ type: 'cas', nameOf: (i) => i.cn }))
  act(() => result.current.ask('delete', items))
  return render(result.current.dialogs)
}

it('says that the keys held in an HSM stay there, only when one is ticked', () => {
  const { unmount } = ask([{ id: 1, cn: 'soft' }, { id: 2, cn: 'hard', uses_hsm: true }])
  expect(screen.getByText('confirmDelete.hsmKeysStay')).toBeInTheDocument()
  unmount()
  ask([{ id: 1, cn: 'soft' }])
  expect(screen.getByText('confirmDelete.effect.ca')).toBeInTheDocument()
  expect(screen.queryByText('confirmDelete.hsmKeysStay')).toBeNull()
})

it('says how many revocations stay for the return of the CAs once it is known', async () => {
  cas.keptRevocations = vi.fn().mockResolvedValue(3)
  const { result } = renderHook(() => useBulkAction({ type: 'cas', nameOf: (i) => i.cn }))
  act(() => result.current.ask('delete', [{ id: 1, cn: 'a' }, { id: 2, cn: 'b' }]))
  expect(cas.keptRevocations).toHaveBeenCalledWith([1, 2])
  await waitFor(() => {
    const { unmount, queryByText } = render(result.current.dialogs)
    const said = queryByText('confirmDelete.keptRevocations')
    unmount()
    expect(said).not.toBeNull()
  })
})
