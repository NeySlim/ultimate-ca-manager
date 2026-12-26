import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (vars ? `${key} ${JSON.stringify(vars)}` : key) }),
}))

import RestoreReport from '../RestoreReport'

const reload = vi.fn()
beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('location', { ...window.location, reload })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  reload.mockClear()
})

const show = (data) => render(
  <MemoryRouter><RestoreReport data={data} onClose={vi.fn()} /></MemoryRouter>
)

describe('RestoreReport', () => {
  it('lists every warning, one per line, and does not reload', () => {
    show({
      users: 2, cas: 1, certificates: 5, restart_requested: true,
      todo: ['No new CRL could be signed for: Root CA', 'Section not restored by this version: hsm_providers'],
    })
    expect(screen.getByText('No new CRL could be signed for: Root CA')).toBeTruthy()
    expect(screen.getByText('Section not restored by this version: hsm_providers')).toBeTruthy()
    act(() => { vi.advanceTimersByTime(10000) })
    expect(reload).not.toHaveBeenCalled()
  })

  it('folds what was only done, apart from what is left to do', () => {
    show({
      users: 1, cas: 1, certificates: 1, restart_requested: true,
      todo: ['No new CRL could be signed for: Root CA', 'Orders closed: 3'], todo_info: ['Orders closed: 3'],
    })
    const [left, done] = document.querySelectorAll('.restore-todo')
    expect(left).toHaveTextContent(/^No new CRL could be signed for: Root CA$/)
    expect(done).toHaveTextContent(/^Orders closed: 3$/)
    expect(done.closest('details')).not.toHaveAttribute('open')
    expect(screen.getByText(/settings\.restoreReportDetails .*"count":1/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'settings.restoreReportAuditLink', hidden: true })).toHaveAttribute('href', '/audit')
  })

  it('says nothing is left to do when every line only tells what was done', () => {
    show({ users: 1, cas: 1, certificates: 1, restart_requested: true, todo: ['Orders closed: 3'], todo_info: ['Orders closed: 3'] })
    expect(screen.queryByText('settings.restoreReportTodo')).toBeNull()
  })

  it('reloads on close when there were warnings', () => {
    show({ todo: ['x'], restart_requested: false, restart_detail: 'restart it' })
    fireEvent.click(screen.getByRole('button', { name: 'common.close' }))
    expect(reload).toHaveBeenCalled()
  })

  it('without warnings keeps the simple success and reloads after two seconds', () => {
    show({ users: 2, cas: 1, certificates: 5, todo: [], restart_requested: true })
    expect(screen.queryByText('settings.restoreReportTodo')).toBeNull()
    act(() => { vi.advanceTimersByTime(2000) })
    expect(reload).toHaveBeenCalled()
  })

  it('keeps the manual restart instruction on screen when the restart was not obtained', () => {
    show({ users: 2, cas: 1, certificates: 5, todo: [], restart_requested: false, restart_detail: 'systemd refused' })
    act(() => { vi.advanceTimersByTime(10000) })
    expect(reload).not.toHaveBeenCalled()
    expect(screen.getByText(/settings.restoreReportRestartManual.*systemd refused/)).toBeTruthy()
  })

  it('says nothing was restored, without a restart line, when the archive carried no section', () => {
    show({ sections_carried: [], sections_not_restored: ['future_thing'], todo: ['Section not restored by this version: future_thing'] })
    expect(screen.getByText('settings.restoreReportNothingRestored')).toBeTruthy()
    expect(screen.queryByText(/restoreReportRestartManual/)).toBeNull()
    expect(screen.queryByText(/backupRestored/)).toBeNull()
    expect(screen.getByText('Section not restored by this version: future_thing')).toBeTruthy()
  })
})
