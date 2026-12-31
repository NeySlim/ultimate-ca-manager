import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

const mocks = vi.hoisted(() => ({
  cabfPreflight: vi.fn(), update: vi.fn(), navigate: vi.fn(),
  showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn(),
}))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key, p) => (p ? `${key} ${JSON.stringify(p)}` : key) }) }))
vi.mock('react-router', () => ({ useNavigate: () => mocks.navigate }))
vi.mock('../../../contexts/NotificationContext', () => ({
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError, showConfirm: mocks.showConfirm }),
}))
vi.mock('../../../services', () => ({ casService: { cabfPreflight: mocks.cabfPreflight, update: mocks.update } }))

import { CabfModeSection } from '../CabfModeSection'

const CA = { id: 7, descr: 'Issuing', cabf_mode: false, cabf_validation_type: null, cabf_enabled_at: null, pending: false }
const BLOCKER = { severity: 'blocker', section: '4.2.2.1', code: 'cabf.caa_identity_missing', message: 'no CAA issuer domain name is configured' }
const DUTIES = { severity: 'warning', section: '1.1', code: 'cabf.operator_duties', message: 'remain the operator duties' }
const report = (extra = {}) => ({
  data: {
    ca_id: 7, cabf_mode: false, br_version: '2.3.2', can_enable: false, findings: [BLOCKER, DUTIES],
    issued_before_activation: { active: 12, checked: 12, nonconform: 3, nonconform_ids: [1, 2, 3], truncated: false }, ...extra,
  },
})

const openDialog = async () => {
  fireEvent.click(screen.getByText('cas.cabf.turnOn'))
  return screen.findByTestId('cabf-activate-dialog')
}

describe('CabfModeSection', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows nothing for a CA awaiting its certificate', () => {
    const { container } = render(<CabfModeSection ca={{ ...CA, pending: true }} canWrite />)
    expect(container.textContent).toBe('')
  })

  it('lists the blockers of the preflight with their section and a link to the setting, and cannot confirm', async () => {
    mocks.cabfPreflight.mockResolvedValue(report())
    render(<CabfModeSection ca={CA} canWrite />)
    expect(screen.getByTestId('cabf-mode').textContent).toContain('cas.cabf.off')
    const dialog = await openDialog()
    // The code worded in the interface's language (this mock returns the key), not the server's English
    await within(dialog).findByText(/^cabf\.codes\.caa_identity_missing/)
    expect(dialog.textContent).not.toContain(BLOCKER.message)
    expect(mocks.cabfPreflight).toHaveBeenCalledWith(7)
    const row = within(dialog).getByText(/^cabf\.codes\.caa_identity_missing/).closest('li')
    expect(row.textContent).toContain('BR 4.2.2.1')
    expect(row.textContent).toContain('cabf.caa_identity_missing')
    expect(within(dialog).getByText('cas.cabf.blocked')).toBeTruthy()
    expect(dialog.textContent).toContain('cas.cabf.issuedBefore')
    expect(within(dialog).getByTestId('cabf-confirm')).toBeDisabled()
    fireEvent.click(within(row).getByText('cas.cabf.fix.caaIdentity'))
    expect(mocks.navigate).toHaveBeenCalledWith('/acme?tab=config')
  })

  it('turns the mode on with the validation type chosen once the preflight has no blocker', async () => {
    mocks.cabfPreflight.mockResolvedValue(report({ can_enable: true, findings: [DUTIES] }))
    mocks.update.mockResolvedValue({ data: { ...CA, cabf_mode: true, cabf_validation_type: 'ov' } })
    const onChanged = vi.fn()
    render(<CabfModeSection ca={CA} canWrite onChanged={onChanged} />)
    const dialog = await openDialog()
    await within(dialog).findByText(/^cabf\.codes\.operator_duties/)
    fireEvent.change(within(dialog).getByLabelText('cas.cabf.validationType'), { target: { value: 'ov' } })
    fireEvent.click(within(dialog).getByTestId('cabf-confirm'))
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith(7, { cabfMode: true, cabfValidationType: 'ov' }))
    expect(onChanged).toHaveBeenCalledWith(expect.objectContaining({ cabf_mode: true }))
    expect(mocks.showSuccess).toHaveBeenCalledWith('cas.cabf.turnedOn')
  })

  it('shows the findings of a refusal at confirmation in the dialog', async () => {
    mocks.cabfPreflight.mockResolvedValue(report({ can_enable: true, findings: [DUTIES] }))
    const refused = Object.assign(new Error('The CA/Browser Forum mode cannot be turned on'), {
      status: 409, data: { details: { findings: [{ ...BLOCKER, code: 'cabf.cluster_node_version', section: '-', message: 'node n2 runs 3.6' }] } },
    })
    mocks.update.mockRejectedValue(refused)
    render(<CabfModeSection ca={CA} canWrite />)
    const dialog = await openDialog()
    await within(dialog).findByText(/^cabf\.codes\.operator_duties/)
    // The findings of the opening state things; those met at the confirmation refuse it
    expect(within(dialog).queryByRole('alert')).toBeNull()
    fireEvent.click(within(dialog).getByTestId('cabf-confirm'))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('cabf.codes.cluster_node_version')
    expect(within(dialog).getByTestId('cabf-confirm')).toBeDisabled()
    expect(mocks.showError).not.toHaveBeenCalled()
  })

  it('shows a CA in the mode with its type and date, and says why it cannot be turned off', async () => {
    mocks.showConfirm.mockResolvedValue(true)
    mocks.update.mockRejectedValue(Object.assign(new Error('BR 1.1: Issuing is a TLS subordinate of Root'), { status: 409 }))
    render(<CabfModeSection ca={{ ...CA, cabf_mode: true, cabf_validation_type: 'dv', cabf_enabled_at: '2026-12-01T10:00:00Z' }} canWrite />)
    const section = screen.getByTestId('cabf-mode')
    expect(section.textContent).toContain('cas.cabf.on')
    expect(section.textContent).toContain('DV')
    expect(section.textContent).not.toContain('cas.cabf.never')
    fireEvent.click(screen.getByText('cas.cabf.turnOff'))
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith(7, { cabfMode: false }))
    expect(mocks.showError).toHaveBeenCalledWith('BR 1.1: Issuing is a TLS subordinate of Root')
  })

  it('does not offer to turn off a CA its parent keeps in the mode, and says why', () => {
    render(<CabfModeSection ca={{ ...CA, cabf_mode: true, cabf_validation_type: 'dv' }} parent={{ descr: 'Root', cabf_mode: true }} canWrite />)
    const off = screen.getByText('cas.cabf.turnOff')
    expect(off).toBeDisabled()
    expect(off.getAttribute('title')).toBe('cas.cabf.keptByParent {"name":"Root"}')
    fireEvent.click(off)
    expect(mocks.showConfirm).not.toHaveBeenCalled()
  })

  it('sends the OCSP validity blocker to the security settings, where that setting is', async () => {
    mocks.cabfPreflight.mockResolvedValue(report({ findings: [{ severity: 'blocker', section: '4.9.9',
      code: 'cabf.ocsp_validity', message: '4 hours is too short', params: { min: 8, hours: 4 } }] }))
    render(<CabfModeSection ca={CA} canWrite />)
    const dialog = await openDialog()
    const row = (await within(dialog).findByText(/^cabf\.codes\.ocsp_validity/)).closest('li')
    fireEvent.click(within(row).getByText('cas.cabf.fix.securitySettings'))
    expect(mocks.navigate).toHaveBeenCalledWith('/settings?tab=security#set-ocsp_response_validity_hours')
  })

  it('offers no action without the right to change the CA', () => {
    render(<CabfModeSection ca={CA} />)
    expect(screen.queryByText('cas.cabf.turnOn')).toBeNull()
  })
})
