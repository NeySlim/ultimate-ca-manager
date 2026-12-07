/**
 * The RA certificate switch of a SCEP profile (#481): off by default, its short Windows and Apple
 * warning shown once it is on, and `ra_enabled` sent with the profile.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const mocks = vi.hoisted(() => ({
  getIntuneApps: vi.fn(),
  createProfile: vi.fn(),
  updateProfile: vi.fn(),
  t: vi.fn((key) => key),
  showSuccess: vi.fn(),
  showError: vi.fn(),
}))

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: mocks.t }) }))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError }),
}))
vi.mock('../../../services', () => ({ scepService: mocks }))

import ScepProfileForm from '../ScepProfileForm'

const CAS = [{ id: 3, refid: 'ca-3', descr: 'Issuing CA' }]
const PROFILE = {
  id: 5, name: 'Windows', url_slug: 'windows', ca_refid: 'ca-3', template_id: null,
  auto_approve: true, enabled: true, intune_enabled: false, ra_enabled: true,
}

describe('ScepProfileForm and the RA certificate', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getIntuneApps.mockResolvedValue({ data: [] })
    mocks.createProfile.mockResolvedValue({ data: { id: 1 } })
    mocks.updateProfile.mockResolvedValue({ data: PROFILE })
  })

  it('is off for a new profile, warns once on, and sends ra_enabled', async () => {
    render(<ScepProfileForm profile={null} cas={CAS} templates={[]} onClose={vi.fn()} onSaved={vi.fn()} />)
    const box = await screen.findByLabelText('scep.raEnabled')
    expect(box).not.toBeChecked()
    expect(screen.queryByText('scep.raWarning')).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('common.name'), { target: { value: 'Windows' } })
    fireEvent.change(screen.getByLabelText('common.certificateAuthority'), { target: { value: '3' } })
    fireEvent.click(box)
    expect(screen.getByText('scep.raWarning')).toBeInTheDocument()
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(mocks.createProfile).toHaveBeenCalled())
    expect(mocks.createProfile.mock.calls[0][0]).toMatchObject({ ra_enabled: true })
  })

  it('keeps the saved value of a profile that has it, and can turn it off', async () => {
    render(<ScepProfileForm profile={PROFILE} cas={CAS} templates={[]} onClose={vi.fn()} onSaved={vi.fn()} />)
    const box = await screen.findByLabelText('scep.raEnabled')
    expect(box).toBeChecked()
    fireEvent.click(box)
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(mocks.updateProfile).toHaveBeenCalled())
    expect(mocks.updateProfile.mock.calls[0]).toEqual([5, expect.objectContaining({ ra_enabled: false })])
  })
})
