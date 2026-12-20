/**
 * The deployment assistant turns automatic renewal on from the Deployment section: the Automatic
 * renewal section already loaded takes it into its loaded copy and its draft (no read again), so a
 * draft in progress survives and a later save of that section never writes back `enabled: false`.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../settings/AutoRenewalSection', () => ({
  default: ({ arSettings, setArSettings, handleArSave }) => (
    <>
      <output data-testid="ar-enabled">{String(arSettings.enabled)}</output>
      <input aria-label="ar-days" value={arSettings.days_before_expiry} onChange={(e) => setArSettings({ ...arSettings, days_before_expiry: Number(e.target.value) })} />
      <button type="button" onClick={() => handleArSave()}>ar-save</button>
    </>
  ),
}))
// The assistant itself is tested on its own: here, its Terminer with the box checked calls back
vi.mock('../settings/DeploySection', () => ({
  default: ({ onAutoRenewalChanged }) => <button type="button" onClick={() => onAutoRenewalChanged?.()}>wizard-enabled-renewal</button>,
}))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true, permissions: ['*'],
  }),
}))

import './pageRenderingSetup.jsx'
import SettingsPage from '../SettingsPage'
import { settingsService } from '../../services/settings.service'
import { dropAllDrafts } from '../../lib/draftMemory'

const AR = { enabled: false, days_before_expiry: 30, renewal_sources: ['manual'], notify_on_renewal: true, notify_on_failure: true, notify_emails: [], min_lifetime_seconds: 129600 }

beforeEach(() => {
  settingsService.getAll = vi.fn().mockResolvedValue({ data: { system_name: 'PKI' } })
  settingsService.getEmailSettings = vi.fn().mockResolvedValue({ data: {} })
  settingsService.getAutoRenewalSettings = vi.fn().mockResolvedValue({ data: AR })
  settingsService.updateAutoRenewalSettings = vi.fn().mockImplementation(async (body) => ({ data: body }))
  window.history.replaceState(null, '', '/settings')
})
afterEach(() => { vi.clearAllMocks(); dropAllDrafts() })

describe('14 the assistant turns automatic renewal on', { timeout: 20000 }, () => {
  it('14 keeps the section draft and never saves enabled: false afterwards, without reading again', async () => {
    render(<MemoryRouter initialEntries={['/settings?tab=autoRenewal']}><SettingsPage /></MemoryRouter>)
    await waitFor(() => expect(screen.getByLabelText('ar-days')).toHaveValue('30'))
    expect(screen.getByTestId('ar-enabled')).toHaveTextContent('false')
    const reads = settingsService.getAutoRenewalSettings.mock.calls.length

    fireEvent.change(screen.getByLabelText('ar-days'), { target: { value: '45' } })
    fireEvent.click(await screen.findByRole('button', { name: 'wizard-enabled-renewal' }))
    expect(screen.getByTestId('ar-enabled')).toHaveTextContent('true')
    expect(screen.getByLabelText('ar-days')).toHaveValue('45')
    expect(settingsService.getAutoRenewalSettings).toHaveBeenCalledTimes(reads)

    fireEvent.click(screen.getByRole('button', { name: 'ar-save' }))
    await waitFor(() => expect(settingsService.updateAutoRenewalSettings).toHaveBeenCalled())
    expect(settingsService.updateAutoRenewalSettings.mock.calls[0][0]).toMatchObject({ enabled: true, days_before_expiry: 45 })
  })

  it('14 counts no pending change of its own once the setting is merged', async () => {
    render(<MemoryRouter initialEntries={['/settings?tab=autoRenewal']}><SettingsPage /></MemoryRouter>)
    await waitFor(() => expect(screen.getByLabelText('ar-days')).toHaveValue('30'))
    fireEvent.click(await screen.findByRole('button', { name: 'wizard-enabled-renewal' }))
    expect(screen.getByTestId('ar-enabled')).toHaveTextContent('true')
    expect(document.getElementById('settings-savebar')).not.toHaveClass('dirty')
  })
})
