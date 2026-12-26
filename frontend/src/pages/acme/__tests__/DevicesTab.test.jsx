/** The Devices view of the ACME page (#515): the list, the settings, the import and the removal. */
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { pickAction } from '../../../test/moreActions'

const mocks = vi.hoisted(() => ({
  service: Object.fromEntries(['getDeviceSettings', 'updateDeviceSettings', 'getDevices', 'getDevice', 'createDevice',
    'updateDevice', 'deleteDevice', 'importDevices'].map((k) => [k, vi.fn()])),
  bulkRevoke: vi.fn(), showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), copy: vi.fn(), canWrite: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, values) => (values ? `${key} ${Object.values(values).join(' ')}` : key),
    i18n: { language: 'en' },
  }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../services', () => ({ acmeService: mocks.service, certificatesService: { bulkRevoke: mocks.bulkRevoke } }))
vi.mock('../../../contexts', () => ({
  useMobile: () => ({ isMobile: false }),
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError, showWarning: mocks.showWarning }),
}))
vi.mock('../../../hooks', async () => ({
  usePersistedState: (await vi.importActual('../../../hooks/usePersistedState')).usePersistedState,
  useClipboard: () => ({ copy: mocks.copy }),
  usePermission: () => ({ canWrite: mocks.canWrite }),
}))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

import DevicesTab from '../DevicesTab'
import { WithDockSlot } from '../../protocols/__tests__/withDockSlot'

const alice = { id: 3, identifier: 'C02ABC', name: 'alice-iphone', san_dns: [], san_email: ['alice@example.test'], enabled: true, created_at: '2026-12-01T00:00:00Z', last_issued_at: null }
const held = [{ id: 41, serial_number: '0A', valid_to: '2027-01-01T00:00:00Z' }, { id: 42, serial_number: '0B', valid_to: '2027-02-01T00:00:00Z' }]
const settings = { enabled: false, issuing_ca_id: null, profile: '', identifier_in_san: false, directory_url: 'https://ca.example.test/acme/device/directory', problem: 'Choose the CA', warnings: [] }
const cas = [
  { id: 1, name: 'Devices CA', has_private_key: true },
  { id: 2, name: 'Public CA', has_private_key: true, cabf_mode: true },
]
const refusal = (message, field) => Object.assign(new Error(message), { data: { details: { field } } })

const openSettings = async () => {
  fireEvent.click(await screen.findByRole('button', { name: 'common.settings' }))
  return screen.findByTestId('acme-device-settings-dialog')
}

// The page holds the head's button: its click opens the form, the form's close puts it back
function Held() {
  const [creating, setCreating] = useState(false)
  return <><button type="button" onClick={() => setCreating(true)}>head add</button><DevicesTab cas={cas} canWrite canDelete creating={creating} onCreating={setCreating} /></>
}
const show = (props = {}) => render(
  <WithDockSlot><DevicesTab cas={cas} profileNames={['phones']} canWrite canDelete {...props} /></WithDockSlot>)

describe('DevicesTab', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.canWrite.mockReturnValue(true)
    mocks.copy.mockResolvedValue(true)
    mocks.service.getDeviceSettings.mockResolvedValue({ data: settings })
    mocks.service.getDevices.mockResolvedValue({ data: { items: [alice], meta: { page: 1, per_page: 50, total: 1 } } })
    mocks.service.getDevice.mockResolvedValue({ data: { ...alice, valid_certificates: held } })
    mocks.service.deleteDevice.mockResolvedValue({ data: { valid_certificates: held } })
    mocks.bulkRevoke.mockResolvedValue({ data: { success: [41, 42], failed: [] } })
  })

  it('lists the devices and says their total to the page', async () => {
    const onTotal = vi.fn()
    show({ onTotal })
    expect(await screen.findAllByText('C02ABC')).not.toHaveLength(0)
    expect(onTotal).toHaveBeenCalledWith(1)
    fireEvent.change(screen.getByLabelText('acme.devices.search'), { target: { value: ' abc ' } })
    await waitFor(() => expect(mocks.service.getDevices).toHaveBeenLastCalledWith(expect.objectContaining({ search: 'abc', page: 1 })))
    expect(onTotal).toHaveBeenCalledTimes(1)
  })

  it('saves the changed settings only, and offers no CA in CA/Browser Forum mode', async () => {
    mocks.service.updateDeviceSettings.mockResolvedValue({ data: { ...settings, enabled: true, issuing_ca_id: 1 } })
    show()
    const form = await openSettings()
    const ca = within(form).getByLabelText('acme.issuingCA')
    expect(within(ca).queryByText(/Public CA/)).toBeNull()
    const save = within(form).getByRole('button', { name: 'common.save' })
    expect(save).toBeDisabled()
    fireEvent.click(within(form).getByLabelText('acme.devices.enable'))
    fireEvent.change(ca, { target: { value: '1' } })
    fireEvent.click(save)
    await waitFor(() => expect(mocks.service.updateDeviceSettings).toHaveBeenCalledWith({ enabled: true, issuing_ca_id: 1 }))
    await waitFor(() => expect(screen.queryByTestId('acme-device-settings-dialog')).toBeNull())
    expect(screen.getByText('common.enabled')).toBeInTheDocument()
  })

  it('puts a refused setting on its field and keeps what was typed', async () => {
    mocks.service.updateDeviceSettings.mockRejectedValue(refusal('no client authentication', 'profile'))
    show()
    const form = await openSettings()
    const profile = within(form).getByLabelText('acme.devices.profile')
    fireEvent.change(profile, { target: { value: 'phones' } })
    fireEvent.click(within(form).getByRole('button', { name: 'common.save' }))
    expect(await within(form).findByText('no client authentication')).toBeInTheDocument()
    expect(profile).toHaveValue('phones')
    expect(mocks.showError).not.toHaveBeenCalled()
  })

  it('shows the warnings and the problem of a service that is on', async () => {
    mocks.service.getDeviceSettings.mockResolvedValue({ data: { ...settings, enabled: true, warnings: [{ code: 'approval_policy', policy: 'four eyes' }] } })
    show()
    expect(await screen.findByText(/warning\.approval_policy.*four eyes/)).toBeInTheDocument()
    expect(screen.getByText('Choose the CA')).toBeInTheDocument()
  })

  it('says which nodes keep the service off', async () => {
    mocks.service.getDeviceSettings.mockResolvedValue({ data: { ...settings, warnings: [{ code: 'older_nodes', nodes: 'ucm-2', version: '3.12' }] } })
    mocks.service.updateDeviceSettings.mockRejectedValue(Object.assign(new Error('still on an older version: ucm-2'), { data: { details: { nodes: ['ucm-2'] } } }))
    show()
    expect(await screen.findByText(/warning\.older_nodes.*ucm-2/)).toBeInTheDocument()
    const form = await openSettings()
    fireEvent.click(within(form).getByLabelText('acme.devices.enable'))
    fireEvent.click(within(form).getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(mocks.showError).toHaveBeenCalledWith('still on an older version: ucm-2'))
  })

  it('gives the directory and the values of the Apple payload', async () => {
    show()
    expect(await screen.findByTestId('acme-device-directory')).toHaveTextContent(settings.directory_url)
    fireEvent.click(screen.getByRole('button', { name: 'acme.devices.copyDirectory' }))
    await waitFor(() => expect(mocks.copy).toHaveBeenCalledWith(settings.directory_url))
    await openSettings()
    const keys = within(screen.getByTestId('acme-device-payload-values')).getAllByRole('rowheader', { hidden: true }).map((c) => c.textContent)
    expect(keys).toEqual(['DirectoryURL', 'ClientIdentifier', 'KeyType', 'KeySize', 'HardwareBound', 'Attest', 'Subject', 'SubjectAltName'])
  })

  it('adds a device, a refused value on its field', async () => {
    render(<WithDockSlot><Held /></WithDockSlot>)
    await screen.findAllByText('C02ABC')
    fireEvent.click(screen.getByRole('button', { name: 'head add' }))
    const dialog = await screen.findByTestId('acme-device-dialog')
    const submit = within(dialog).getByRole('button', { name: 'acme.devices.add' })
    fireEvent.click(submit)
    expect(await within(dialog).findAllByText('common.required')).toHaveLength(2)
    expect(mocks.service.createDevice).not.toHaveBeenCalled()

    fireEvent.change(within(dialog).getByLabelText('acme.devices.identifier'), { target: { value: 'C02aBc' } })
    fireEvent.change(within(dialog).getByLabelText('acme.devices.name'), { target: { value: 'bob' } })
    fireEvent.change(within(dialog).getByLabelText('acme.devices.sanDns'), { target: { value: 'a.example.test\nb.example.test' } })
    mocks.service.createDevice.mockRejectedValueOnce(refusal('already listed', 'identifier')).mockResolvedValueOnce({})
    fireEvent.click(submit)
    expect(await within(dialog).findByText('already listed')).toBeInTheDocument()
    fireEvent.click(submit)
    await waitFor(() => expect(screen.queryByTestId('acme-device-dialog')).toBeNull())
    expect(mocks.service.createDevice).toHaveBeenLastCalledWith({
      identifier: 'C02aBc', name: 'bob', enabled: true, san_dns: ['a.example.test', 'b.example.test'], san_email: [],
    })
  })

  it('counts the bytes of a name, not its characters', async () => {
    render(<WithDockSlot><Held /></WithDockSlot>)
    await screen.findAllByText('C02ABC')
    fireEvent.click(screen.getByRole('button', { name: 'head add' }))
    const dialog = await screen.findByTestId('acme-device-dialog')
    const submit = within(dialog).getByRole('button', { name: 'acme.devices.add' })
    const name = within(dialog).getByLabelText('acme.devices.name')
    fireEvent.change(within(dialog).getByLabelText('acme.devices.identifier'), { target: { value: 'C02' } })
    fireEvent.change(name, { target: { value: 'é'.repeat(33) } })
    fireEvent.click(submit)
    expect(await within(dialog).findByText('acme.devices.nameTooLong 64')).toBeInTheDocument()
    expect(mocks.service.createDevice).not.toHaveBeenCalled()
    mocks.service.createDevice.mockResolvedValueOnce({})
    fireEvent.change(name, { target: { value: 'é'.repeat(32) } })
    fireEvent.click(submit)
    await waitFor(() => expect(mocks.service.createDevice).toHaveBeenCalled())
  })

  it('shows the lines an import skipped', async () => {
    mocks.service.importDevices.mockResolvedValue({ data: { imported: 1, skipped: 1, errors: [{ line: 3, error: 'already there' }] } })
    show()
    await screen.findAllByText('C02ABC')
    fireEvent.click(screen.getByRole('button', { name: 'acme.devices.import' }))
    const dialog = await screen.findByTestId('acme-device-import-dialog')
    const file = new File(['identifier,name'], 'd.csv', { type: 'text/csv' })
    fireEvent.change(within(dialog).getByLabelText('acme.devices.importFile'), { target: { files: [file] } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'acme.devices.import' }))
    expect(await within(dialog).findByText(/importLine 3 already there/)).toBeInTheDocument()
    expect(mocks.service.importDevices).toHaveBeenCalledWith(file)
  })

  const openRemoval = async () => {
    show()
    await screen.findAllByText('C02ABC')
    pickAction(document.querySelector('tbody [aria-haspopup="menu"]'), 'acme.devices.remove')
    const dialog = await screen.findByTestId('acme-device-remove-dialog')
    await within(dialog).findByTestId('acme-device-removal-certs')
    return dialog
  }

  it('lists the valid certificates at removal and revokes none unless asked', async () => {
    const dialog = await openRemoval()
    expect(within(dialog).getByText('0A')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('acme.devices.revokeToo')).not.toBeChecked()
    fireEvent.click(within(dialog).getByRole('button', { name: 'acme.devices.remove' }))
    await waitFor(() => expect(mocks.showSuccess).toHaveBeenCalled())
    expect(mocks.service.deleteDevice).toHaveBeenCalledWith(3)
    expect(mocks.bulkRevoke).not.toHaveBeenCalled()
  })

  it('revokes what the server still lists once the device is gone, and says what is left', async () => {
    mocks.bulkRevoke.mockResolvedValue({ data: { success: [41], failed: [{ id: 42 }] } })
    const dialog = await openRemoval()
    fireEvent.click(within(dialog).getByLabelText('acme.devices.revokeToo'))
    fireEvent.click(within(dialog).getByRole('button', { name: 'acme.devices.remove' }))
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith('acme.devices.removedNotRevoked alice-iphone 1'))
    expect(mocks.bulkRevoke).toHaveBeenCalledWith([41, 42], 'cessationOfOperation')
    expect(mocks.service.deleteDevice.mock.invocationCallOrder[0]).toBeLessThan(mocks.bulkRevoke.mock.invocationCallOrder[0])
  })

  it('offers no revocation without the right to revoke', async () => {
    mocks.canWrite.mockImplementation((area) => area !== 'certificates')
    const dialog = await openRemoval()
    expect(within(dialog).queryByLabelText('acme.devices.revokeToo')).toBeNull()
  })

  it('changes nothing without write:acme', async () => {
    show({ canWrite: false, canDelete: false })
    await screen.findAllByText('C02ABC')
    const form = await openSettings()
    expect(within(form).getByLabelText('acme.devices.enable')).toBeDisabled()
    expect(within(form).queryByRole('button', { name: 'common.save' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'acme.devices.import' })).toBeNull()
    expect(screen.queryByTitle('acme.devices.remove')).toBeNull()
  })
})
