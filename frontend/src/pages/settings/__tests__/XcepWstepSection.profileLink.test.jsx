/** A link to /settings?tab=xcepWstep&profile=<id> (a refused connector deletion) opens that profile's editor. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'

const mocks = vi.hoisted(() => ({ editorProps: null, get: vi.fn(), showError: vi.fn() }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showError: mocks.showError }) }))
vi.mock('../../../services', () => ({
  casService: { getAll: () => Promise.resolve({ data: [] }) },
  windowsProfilesService: { get: mocks.get },
}))
vi.mock('../WindowsSettingsPanel', () => ({ default: () => null }))
vi.mock('../WindowsProfileList', () => ({ default: () => null }))
vi.mock('../WindowsWithdrawal', () => ({ default: () => null }))
vi.mock('../WindowsProfileEditor', () => ({
  default: (props) => { mocks.editorProps = props; return <div data-testid="editor" /> },
}))

import XcepWstepSection from '../XcepWstepSection'

let location = null
function Where() { location = useLocation(); return null }
const show = (entry) => render(
  <MemoryRouter initialEntries={[entry]}>
    <XcepWstepSection hasPermission={() => true} />
    <Where />
  </MemoryRouter>)

beforeEach(() => {
  mocks.editorProps = null
  mocks.get.mockReset().mockResolvedValue({ data: { id: 4, name: 'corp' } })
  mocks.showError.mockReset()
})

describe('a link to a profile', () => {
  it('opens the named profile and leaves the section in the address', async () => {
    show('/settings?tab=xcepWstep&profile=4')
    await screen.findByTestId('editor')
    expect(mocks.get).toHaveBeenCalledWith(4)
    expect(mocks.editorProps.profile).toEqual({ id: 4, name: 'corp' })
    await waitFor(() => expect(location.search).toBe('?tab=xcepWstep'))
  })

  it('says so when the profile is gone', async () => {
    mocks.get.mockRejectedValue(Object.assign(new Error('Profile not found'), { status: 404 }))
    show('/settings?tab=xcepWstep&profile=9')
    await waitFor(() => expect(mocks.showError).toHaveBeenCalledWith('Profile not found'))
    expect(screen.queryByTestId('editor')).not.toBeInTheDocument()
  })

  it('opens nothing without the parameter', async () => {
    show('/settings?tab=xcepWstep')
    await waitFor(() => expect(location).not.toBeNull())
    expect(mocks.get).not.toHaveBeenCalled()
  })
})
