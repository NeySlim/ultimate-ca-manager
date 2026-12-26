/**
 * The Windows autoenrollment section opens the forest wizard: only for an account that can set the
 * SPN and upload a keytab, never before the shared settings answered nor over a pending draft of
 * them, and its close reads the profiles and the shared settings again.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render as rtlRender, screen, fireEvent, waitFor, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

// A stable t, as react-i18next gives: the panel reads its settings again when t changes
const i18n = vi.hoisted(() => ({ t: (key) => key, i18n: { language: 'en' } }))
vi.mock('react-i18next', () => ({
  useTranslation: () => i18n,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const notify = vi.hoisted(() => ({ showWarning: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showSuccess: vi.fn(), showConfirm: vi.fn() }))
vi.mock('../../../contexts', () => ({ useNotification: () => notify }))
vi.mock('../../../hooks/useSaveParts', async (original) => ({ ...await original(), useSavePart: () => {} }))
const api = vi.hoisted(() => ({ settings: vi.fn(), list: vi.fn() }))
vi.mock('../../../services', () => ({
  casService: { getAll: () => Promise.resolve({ data: [] }) },
  windowsProfilesService: { getSettings: api.settings, list: api.list, getWithdrawal: () => Promise.resolve({ data: { profiles: 1 } }) },
  mtlsService: { getSettings: () => Promise.resolve({ data: { enabled: true } }) },
}))
const wizard = vi.hoisted(() => ({ props: null }))
vi.mock('../WindowsForestWizard', () => ({
  default: (props) => { wizard.props = props; return <div data-testid="forest-wizard" /> },
}))

vi.mock('../WindowsProfileEditor', () => ({
  default: ({ onSaved }) => <button type="button" onClick={onSaved}>editor saved</button>,
}))

import XcepWstepSection from '../XcepWstepSection'

const SETTINGS = { xcep_enabled: true, kerberos_enabled: false, kerberos_spn: '', library_available: true, default_profile: null }
const ALL = ['write:xcep', 'read:xcep', 'read:kerberos', 'write:kerberos']
const OPEN = 'xcepWstep.forestWizard.open'
const render = (granted = ALL) => rtlRender(<XcepWstepSection hasPermission={(p) => granted.includes(p)} />, { wrapper: MemoryRouter })
const forestButtons = () => screen.queryAllByRole('button', { name: OPEN })

beforeEach(() => {
  wizard.props = null
  api.settings.mockReset().mockResolvedValue({ data: SETTINGS })
  api.list.mockReset().mockResolvedValue({ data: [{ id: 1, name: 'p', realm: 'CORP.EXAMPLE', state: 'complete', enabled: true }], meta: { total: 1 } })
})

describe('the add forest button', () => {
  it('the add forest button needs write:xcep, read:kerberos and write:kerberos', async () => {
    const { unmount } = render()
    await waitFor(() => expect(forestButtons()).toHaveLength(1))
    unmount()
    for (const missing of ['write:xcep', 'read:kerberos', 'write:kerberos']) {
      const view = render(ALL.filter((p) => p !== missing))
      await screen.findByText('xcepWstep.sharedTitle', { selector: 'legend' })
      await waitFor(() => expect(api.list).toHaveBeenCalled())
      expect(forestButtons(), missing).toHaveLength(0)
      view.unmount()
    }
  })

  it('stands beside Add a profile, which turns secondary, and leads the empty block', async () => {
    const { unmount } = render()
    await waitFor(() => expect(forestButtons()).toHaveLength(1))
    expect(forestButtons()[0]).toHaveClass('primary')
    expect(screen.getByRole('button', { name: 'xcepWstep.addProfile' })).not.toHaveClass('primary')
    unmount()
    api.list.mockResolvedValue({ data: [], meta: { total: 0 } })
    render()
    await screen.findByText('xcepWstep.noProfiles')
    const [first, second] = screen.getAllByRole('button', { name: /forestWizard\.open|addProfile/ })
    expect(first).toHaveTextContent(OPEN)
    expect(first).toHaveClass('primary')
    expect(second).toHaveTextContent('xcepWstep.addProfile')
    expect(second).not.toHaveClass('primary')
  })

  it('the button waits for the first settings load and is off while the shared settings have pending changes', async () => {
    let answer
    api.settings.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    render()
    await waitFor(() => expect(forestButtons()).toHaveLength(1))
    expect(forestButtons()[0]).toBeDisabled()
    await act(async () => { answer({ data: SETTINGS }) })
    await waitFor(() => expect(forestButtons()[0]).toBeEnabled())
    // A switch turned in the shared settings is a draft the save bar holds: the wizard waits for it
    fireEvent.click(screen.getByRole('checkbox', { name: /xcepWstep\.kerberosTitle/ }))
    await waitFor(() => expect(forestButtons()[0]).toBeDisabled())
    expect(screen.getByText('xcepWstep.forestWizard.pendingChanges')).toBeInTheDocument()
    expect(forestButtons()[0]).toHaveAttribute('aria-describedby', 'windows-forest-wait')
    fireEvent.click(screen.getByRole('checkbox', { name: /xcepWstep\.kerberosTitle/ }))
    await waitFor(() => expect(forestButtons()[0]).toBeEnabled())
  })

  it('stays off when the first settings load failed', async () => {
    api.settings.mockRejectedValue(new Error('down'))
    render()
    await waitFor(() => expect(forestButtons()).toHaveLength(1))
    await waitFor(() => expect(api.settings).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(forestButtons()[0]).toBeDisabled()
  })

  it('closing reloads the profile list and the shared settings', async () => {
    render()
    await waitFor(() => expect(forestButtons()[0]).toBeEnabled())
    fireEvent.click(forestButtons()[0])
    expect(screen.getByTestId('forest-wizard')).toBeInTheDocument()
    const lists = api.list.mock.calls.length
    const reads = api.settings.mock.calls.length
    act(() => wizard.props.onResume({ step: 2, connectorId: 4 }))
    act(() => wizard.props.onClose())
    expect(screen.queryByTestId('forest-wizard')).toBeNull()
    await waitFor(() => expect(api.list.mock.calls.length).toBe(lists + 1))
    await waitFor(() => expect(api.settings.mock.calls.length).toBe(reads + 1))
    // The resume survives the close: a reopening is handed where it stopped
    fireEvent.click(forestButtons()[0])
    expect(wizard.props.resume).toEqual({ step: 2, connectorId: 4 })
  })

  it('a profile saved reads the list again but not the shared settings, whose draft stays', async () => {
    render()
    await waitFor(() => expect(forestButtons()[0]).toBeEnabled())
    fireEvent.click(screen.getByRole('checkbox', { name: /xcepWstep\.kerberosTitle/ }))
    await waitFor(() => expect(forestButtons()[0]).toBeDisabled())
    const lists = api.list.mock.calls.length
    const reads = api.settings.mock.calls.length
    fireEvent.click(screen.getByRole('button', { name: 'xcepWstep.addProfile' }))
    fireEvent.click(await screen.findByRole('button', { name: 'editor saved' }))
    await waitFor(() => expect(api.list.mock.calls.length).toBe(lists + 1))
    expect(api.settings.mock.calls.length).toBe(reads)
    expect(screen.getByRole('checkbox', { name: /xcepWstep\.kerberosTitle/ })).toBeChecked()
  })
})
