/** Deleting ticked CAs: a key an HSM holds is not destroyed, and the confirmation says so. */
import { act, render, renderHook, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../useWebSocket', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))
vi.mock('../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn() }) }))
vi.mock('../../services', () => ({ casService: {}, certificatesService: {}, csrsService: {}, templatesService: {}, usersService: {} }))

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
