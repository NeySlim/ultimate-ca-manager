/** The mTLS settings: only what was changed is sent, so a form that could not be read erases nothing. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import './pageRenderingSetup.jsx'
import SettingsPage from '../SettingsPage'
import { casService, mtlsService, settingsService } from '../../services'

beforeEach(() => {
  settingsService.getAll = vi.fn().mockResolvedValue({ data: { system_name: 'PKI' } })
  casService.getAll = vi.fn().mockResolvedValue({ data: [{ id: 1, refid: 'ca-1', descr: 'Root' }] })
  mtlsService.getSettings = vi.fn().mockResolvedValue({ data: { enabled: true, required: false, trusted_ca_id: 'ca-1' } })
  mtlsService.updateSettings = vi.fn().mockResolvedValue({ data: {} })
})
afterEach(() => vi.clearAllMocks())

const open = async () => {
  render(<MemoryRouter initialEntries={['/settings?tab=security#set-mtls_enabled']}><SettingsPage /></MemoryRouter>)
  await waitFor(() => expect(document.getElementById('set-mtls_enabled')).not.toBeNull(), { timeout: 5000 })
}
const save = () => act(async () => { fireEvent.click(document.getElementById('settings-save')) })

describe('the save of the mTLS settings', { timeout: 20000 }, () => {
  it('sends the switch alone, not the CA, when the switch alone was changed', async () => {
    await open()
    await waitFor(() => expect(document.getElementById('set-mtls_enabled')).toBeChecked())
    fireEvent.click(document.getElementById('set-mtls_enabled'))
    await save()
    expect(mtlsService.updateSettings).toHaveBeenCalledWith({ enabled: false })
  })

  it('does not clear a CA the page never read', async () => {
    mtlsService.getSettings.mockRejectedValue(new Error('down'))
    render(<MemoryRouter initialEntries={['/settings?tab=security']}><SettingsPage /></MemoryRouter>)
    await waitFor(() => expect(document.getElementById('retry-mtls')).not.toBeNull(), { timeout: 5000 })
    expect(document.querySelectorAll('[id^="set-mtls_"]')).toHaveLength(0)
    expect(document.getElementById('settings-save')).toBeNull()
  })

  it('sends None as no CA', async () => {
    await open()
    await waitFor(() => expect(document.getElementById('set-mtls_trusted_ca_id')).toHaveValue('ca-1'))
    fireEvent.change(document.getElementById('set-mtls_trusted_ca_id'), { target: { value: '' } })
    expect(screen.getByText('settings.mtls.noCa')).toBeInTheDocument()
    await save()
    expect(mtlsService.updateSettings).toHaveBeenCalledWith({ trusted_ca_id: null })
  })
})
