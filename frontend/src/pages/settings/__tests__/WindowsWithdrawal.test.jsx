/**
 * Withdrawing Windows enrollment (#511): offered once no profile remains and something is left,
 * the flagged templates ticked by default, only the ticked ones sent, the flags left counted.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'

const mocks = vi.hoisted(() => ({
  t: (key, opts) => (opts ? `${key}|${Object.entries(opts).map(([k, v]) => `${k}=${v}`).join('|')}` : key),
  notify: { showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn() },
  get: vi.fn(),
  withdraw: vi.fn(),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: mocks.t, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => mocks.notify }))
vi.mock('../../../services', () => ({
  windowsProfilesService: { getWithdrawal: mocks.get, withdraw: mocks.withdraw },
}))

import WindowsWithdrawal from '../WindowsWithdrawal'

const TEMPLATES = [
  { id: 3, name: 'Computer', autoenroll_enabled: true, ad_derived_subject: true },
  { id: 8, name: 'User', autoenroll_enabled: false, ad_derived_subject: true, loses_cn_pattern: true },
]
const ALL = ['read:xcep', 'write:xcep', 'write:wstep', 'write:kerberos', 'write:templates', 'read:templates']
const ACTION = 'xcepWstep.withdraw.action'
const show = (granted = ALL, props = {}) => render(
  <WindowsWithdrawal hasPermission={(p) => granted.includes(p)} reloadKey={0} onWithdrawn={vi.fn()} {...props} />)

beforeEach(() => {
  for (const m of Object.values(mocks.notify)) m.mockReset()
  mocks.get.mockReset().mockResolvedValue({
    data: { profiles: 0, settings_left: true, templates_flagged: 2, templates: TEMPLATES },
  })
  mocks.withdraw.mockReset().mockResolvedValue({ data: { templates_flagged: 1 }, message: 'Windows enrollment withdrawn' })
})

describe('WindowsWithdrawal', () => {
  it('is not offered while a profile remains', async () => {
    mocks.get.mockResolvedValue({ data: { profiles: 1, settings_left: true, templates_flagged: 2, templates: TEMPLATES } })
    show()
    await waitFor(() => expect(mocks.get).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: ACTION })).not.toBeInTheDocument()
  })

  it('is not offered when nothing is left', async () => {
    mocks.get.mockResolvedValue({ data: { profiles: 0, settings_left: false, templates_flagged: 0, templates: [] } })
    show()
    await waitFor(() => expect(mocks.get).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: ACTION })).not.toBeInTheDocument()
  })

  it('says how many templates still carry a flag', async () => {
    show()
    expect(await screen.findByText('xcepWstep.withdraw.templatesLeft|count=2')).toBeInTheDocument()
  })

  it('sends only the templates left ticked, then reads the state again', async () => {
    const onWithdrawn = vi.fn()
    show(ALL, { onWithdrawn })
    fireEvent.click(await screen.findByRole('button', { name: ACTION }))
    const dialog = await screen.findByTestId('windows-withdrawal')
    const boxes = within(dialog).getAllByRole('checkbox')
    expect(boxes).toHaveLength(2)
    expect(boxes.every((b) => b.checked)).toBe(true)
    fireEvent.click(within(dialog).getByLabelText(/User/))
    fireEvent.click(within(dialog).getByRole('button', { name: 'xcepWstep.withdraw.confirm' }))
    await waitFor(() => expect(mocks.withdraw).toHaveBeenCalledWith([3]))
    await waitFor(() => expect(onWithdrawn).toHaveBeenCalled())
    expect(mocks.notify.showSuccess).toHaveBeenCalled()
    expect(mocks.get).toHaveBeenCalledTimes(2)
  })

  it('warns when the listener could not lift the TLS cap', async () => {
    mocks.withdraw.mockResolvedValue({ data: { templates_flagged: 0, listener_reload: 'failed' }, message: 'not applied yet' })
    show()
    fireEvent.click(await screen.findByRole('button', { name: ACTION }))
    fireEvent.click(await screen.findByRole('button', { name: 'xcepWstep.withdraw.confirm' }))
    await waitFor(() => expect(mocks.notify.showWarning).toHaveBeenCalledWith('not applied yet'))
  })

  it('needs the write scopes of the three switches', async () => {
    for (const missing of ['write:xcep', 'write:wstep', 'write:kerberos']) {
      const view = show(ALL.filter((p) => p !== missing))
      await screen.findByText('xcepWstep.withdraw.templatesLeft|count=2')
      expect(screen.queryByRole('button', { name: ACTION }), missing).not.toBeInTheDocument()
      view.unmount()
    }
  })

  it('clears no template without the write scope of templates', async () => {
    show(ALL.filter((p) => p !== 'write:templates'))
    fireEvent.click(await screen.findByRole('button', { name: ACTION }))
    const dialog = await screen.findByTestId('windows-withdrawal')
    const boxes = within(dialog).getAllByRole('checkbox')
    expect(boxes.every((b) => !b.checked && b.disabled)).toBe(true)
    expect(within(dialog).getByText('xcepWstep.withdraw.templatesNeedWrite')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'xcepWstep.withdraw.confirm' }))
    await waitFor(() => expect(mocks.withdraw).toHaveBeenCalledWith([]))
  })

  it('says which ticked template loses its common name pattern', async () => {
    show()
    fireEvent.click(await screen.findByRole('button', { name: ACTION }))
    const dialog = await screen.findByTestId('windows-withdrawal')
    expect(within(dialog).getAllByText('xcepWstep.withdraw.losesCnPattern')).toHaveLength(1)
    fireEvent.click(within(dialog).getByLabelText(/User/))
    expect(within(dialog).queryByText('xcepWstep.withdraw.losesCnPattern')).not.toBeInTheDocument()
  })

  it('is not offered when only template flags are left and they cannot be cleared', async () => {
    mocks.get.mockResolvedValue({ data: { profiles: 0, settings_left: false, templates_flagged: 2 } })
    show(ALL.filter((p) => p !== 'write:templates'))
    expect(await screen.findByText('xcepWstep.withdraw.templatesLeft|count=2')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: ACTION })).not.toBeInTheDocument()
  })

  it('is not offered for template flags alone to whom may write templates but not read them', async () => {
    mocks.get.mockResolvedValue({ data: { profiles: 0, settings_left: false, templates_flagged: 2 } })
    show(ALL.filter((p) => p !== 'read:templates'))
    expect(await screen.findByText('xcepWstep.withdraw.templatesLeft|count=2')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: ACTION })).not.toBeInTheDocument()
  })

  it('needs only the count of the flagged templates to offer the action', async () => {
    mocks.get.mockResolvedValue({ data: { profiles: 0, settings_left: true, templates_flagged: 2 } })
    show(ALL.filter((p) => p !== 'write:templates'))
    fireEvent.click(await screen.findByRole('button', { name: ACTION }))
    const dialog = await screen.findByTestId('windows-withdrawal')
    expect(within(dialog).queryAllByRole('checkbox')).toHaveLength(0)
    // Unnamed is not absent: the dialog keeps the count, never "no template carries a flag"
    expect(within(dialog).queryByText('xcepWstep.withdraw.noTemplates')).not.toBeInTheDocument()
    expect(within(dialog).getByText('xcepWstep.withdraw.templatesLeft|count=2')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'xcepWstep.withdraw.confirm' }))
    await waitFor(() => expect(mocks.withdraw).toHaveBeenCalledWith([]))
  })
})
