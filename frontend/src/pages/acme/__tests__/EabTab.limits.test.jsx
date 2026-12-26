/**
 * Validation types, ACME profiles and quotas of EAB credentials (#491): the consumption in the list,
 * the fields at creation (unrestricted by default) and their edition from the stored state.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { pickPanelAction } from '../../../test/moreActions'
import en from '../../../i18n/locales/en.json'

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  create: vi.fn(),
  patch: vi.fn(),
  showSuccess: vi.fn(),
  showError: vi.fn(),
}))

// The English texts, plurals and interpolation included, so the test reads what a user reads
const t = (key, opts = {}) => {
  const at = (k) => k.split('.').reduce((o, p) => (o == null ? o : o[p]), en)
  const text = (opts.count !== undefined && at(`${key}_${opts.count === 1 ? 'one' : 'other'}`)) || at(key) || key
  return typeof text === 'string' ? text.replace(/\{\{(\w+)\}\}/g, (_, v) => String(opts[v] ?? '')) : key
}

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../../services', () => ({
  acmeService: {
    listEabCredentials: mocks.list,
    createEabCredential: mocks.create,
    patchEabCredential: mocks.patch,
  },
}))

vi.mock('../../../contexts', () => ({
  useMobile: () => ({ isMobile: false }),
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError, showConfirm: vi.fn() }),
}))

vi.mock('../../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }) }))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

import EabTab from '../EabTab'
import { WithDockSlot } from '../../protocols/__tests__/withDockSlot'

const cred = (id, extra = {}) => ({
  id, kid: `kid-${id}`, label: `cred-${id}`, status: 'active', notes: null, created_at: '2026-12-01T00:00:00Z',
  allowed_domains: null, allowed_validation_types: null, allowed_profiles: null, quotas: null, quota_usage: [], ...extra,
})

const renderTab = (props = {}) => render(
  <WithDockSlot>
    <EabTab eabRequired={false} onToggleEabRequired={vi.fn()} creating={false} onCreating={vi.fn()}
      canWrite canDelete profileNames={['web', 'mtls']} {...props} />
  </WithDockSlot>,
)

const group = (dialog, name) => within(within(dialog).getByRole('group', { name }))

describe('EabTab restrictions and quotas', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.patch.mockResolvedValue({ data: {} })
    mocks.create.mockResolvedValue({ data: { kid: 'new', hmac_key: 'secret' } })
  })

  it('lists each quota with what it counts now, and no limit otherwise', async () => {
    mocks.list.mockResolvedValue({ data: [
      cred(1, { quotas: [{}, {}], quota_usage: [
        { count: 10, window_seconds: 600, validation_type: null, used: 3 },
        { count: 2, window_seconds: 3600, validation_type: 'ov', used: 1 },
      ] }),
      cred(2),
    ] })
    renderTab()
    expect(await screen.findByTestId('eab-quotas-1')).toHaveTextContent('3 / 10 in 10 minutes · OV: 1 / 2 in 1 hour')
    expect(screen.getByTestId('eab-quotas-2')).toHaveTextContent('No limit')
  })

  it('shows the types, the profiles and the quotas in the dock', async () => {
    mocks.list.mockResolvedValue({ data: [cred(4, {
      allowed_validation_types: ['dv', 'none'], allowed_profiles: [],
      quota_usage: [{ count: 5, window_seconds: 86400 * 365, validation_type: null, used: 0 }],
    })] })
    renderTab()
    fireEvent.click(await screen.findByRole('button', { name: 'cred-4' }))
    expect(await screen.findByTestId('eab-dock-types-4')).toHaveTextContent('DV, No type')
    expect(screen.getByTestId('eab-dock-profiles-4')).toHaveTextContent('None allowed')
    expect(screen.getByTestId('eab-dock-quotas-4')).toHaveTextContent('0 / 5 in 1 year')
  })

  it('creates unrestricted by default: null types, profiles and quotas', async () => {
    mocks.list.mockResolvedValue({ data: [] })
    renderTab({ creating: true })
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: en.acme.eab.generate }))
    await waitFor(() => expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({
      allowed_validation_types: null, allowed_profiles: null, quotas: null,
    })))
  })

  it('creates with the chosen types, profile and a quota in seconds', async () => {
    mocks.list.mockResolvedValue({ data: [] })
    renderTab({ creating: true })
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: /Restrictions and quotas/ }))
    // From « all », a press keeps the others: DV and OV left after IV, EV and No type are pressed off
    const types = group(dialog, 'Validation types')
    for (const name of ['IV', 'EV', 'No type']) fireEvent.click(types.getByRole('button', { name }))
    expect(types.getByRole('button', { name: 'All types' })).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(group(dialog, 'ACME profiles').getByRole('button', { name: 'mtls' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add a limit' }))
    const row = within(screen.getByTestId('eab-create-quota-0'))
    fireEvent.change(row.getByRole('textbox', { name: 'Certificates' }), { target: { value: '5' } })
    fireEvent.change(row.getByRole('textbox', { name: 'Every' }), { target: { value: '10' } })
    fireEvent.change(row.getByRole('combobox', { name: en.common.duration.unit }), { target: { value: 'minutes' } })
    fireEvent.change(row.getByRole('combobox', { name: 'Type' }), { target: { value: 'ov' } })
    fireEvent.click(within(dialog).getByRole('button', { name: en.acme.eab.generate }))
    await waitFor(() => expect(mocks.create).toHaveBeenCalledWith(expect.objectContaining({
      allowed_validation_types: ['dv', 'ov'], allowed_profiles: ['web'],
      quotas: [{ count: 5, window_seconds: 600, validation_type: 'ov' }],
    })))
  })

  it('reads the quota window as a sliding window, not as a validity that ends', async () => {
    mocks.list.mockResolvedValue({ data: [] })
    renderTab({ creating: true })
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: /Restrictions and quotas/ }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add a limit' }))
    const row = screen.getByTestId('eab-create-quota-0')
    fireEvent.change(within(row).getByRole('textbox', { name: 'Every' }), { target: { value: '10' } })
    fireEvent.change(within(row).getByRole('combobox', { name: en.common.duration.unit }), { target: { value: 'minutes' } })
    expect(within(row).getByText('≈ 10 minutes, sliding window')).toBeInTheDocument()
    expect(row.textContent).not.toMatch(/if issued now/)
  })

  it('refuses a quota of zero or beyond ten years before sending', async () => {
    mocks.list.mockResolvedValue({ data: [] })
    renderTab({ creating: true })
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: /Restrictions and quotas/ }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add a limit' }))
    const row = within(screen.getByTestId('eab-create-quota-0'))
    fireEvent.change(row.getByRole('textbox', { name: 'Certificates' }), { target: { value: '0' } })
    fireEvent.change(row.getByRole('textbox', { name: 'Every' }), { target: { value: '11' } })
    fireEvent.change(row.getByRole('combobox', { name: en.common.duration.unit }), { target: { value: 'years' } })
    fireEvent.click(within(dialog).getByRole('button', { name: en.acme.eab.generate }))
    expect(await within(dialog).findByText('A whole number of at least 1')).toBeInTheDocument()
    expect(within(dialog).getByText('From 1 second to 10 years')).toBeInTheDocument()
    expect(mocks.create).not.toHaveBeenCalled()
  })

  it('edits from the stored state and lifts a restriction with « all »', async () => {
    mocks.list.mockResolvedValue({ data: [cred(7, {
      allowed_validation_types: ['dv'], allowed_profiles: ['gone'],
      quotas: [{ count: 2, window_seconds: 7200, validation_type: null }],
    })] })
    renderTab()
    fireEvent.click(await screen.findByRole('button', { name: 'cred-7' }))
    pickPanelAction(await screen.findByRole('complementary'), 'Edit restrictions and quotas')
    const dialog = await screen.findByRole('dialog')
    const types = group(dialog, 'Validation types')
    expect(types.getByRole('button', { name: 'DV' })).toHaveAttribute('aria-pressed', 'true')
    expect(types.getByRole('button', { name: 'OV' })).toHaveAttribute('aria-pressed', 'false')
    // A stored profile no longer offered stays visible, so it can be removed
    expect(group(dialog, 'ACME profiles').getByRole('button', { name: 'gone' })).toHaveAttribute('aria-pressed', 'true')
    const row = within(screen.getByTestId('eab-edit-quota-0'))
    expect(row.getByRole('textbox', { name: 'Every' })).toHaveValue('2')
    expect(row.getByRole('combobox', { name: en.common.duration.unit })).toHaveValue('hours')
    fireEvent.click(types.getByRole('button', { name: 'All types' }))
    fireEvent.click(group(dialog, 'ACME profiles').getByRole('button', { name: 'gone' }))
    fireEvent.click(row.getByRole('button', { name: 'Remove this limit' }))
    fireEvent.click(within(dialog).getByRole('button', { name: en.common.save }))
    await waitFor(() => expect(mocks.patch).toHaveBeenCalledWith(7, {
      allowed_validation_types: null, allowed_profiles: [], quotas: null,
    }))
  })
})
