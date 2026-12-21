/**
 * Auto-approval without a challenge password (nor Intune) is refused: the form says so under the
 * challenge field before sending, translates the server's refusal the same way, and leaves a
 * profile saved so before saveable while auto-approval and Intune stay as they are.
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
import { challengeProblem } from '../scepChallenge'

const CAS = [{ id: 3, refid: 'ca-3', descr: 'Issuing CA' }]
const PROFILE = {
  id: 5, name: 'Devices', url_slug: 'devices', ca_refid: 'ca-3', template_id: null, description: '',
  auto_approve: true, enabled: true, intune_enabled: false, ra_enabled: false, challenge_set: false,
}
const NEEDED = 'scep.autoApproveNeedsChallenge'
const challengeError = () => document.getElementById('err-scep-profile-challenge')?.textContent ?? null

const fillNew = async () => {
  render(<ScepProfileForm profile={null} cas={CAS} templates={[]} onClose={vi.fn()} onSaved={vi.fn()} />)
  fireEvent.change(await screen.findByLabelText('common.name'), { target: { value: 'Devices' } })
  fireEvent.change(screen.getByLabelText('common.certificateAuthority'), { target: { value: '3' } })
  fireEvent.click(screen.getByLabelText('scep.autoApprove'))
}

describe('challengeProblem', () => {
  const form = { auto_approve: true, intune_enabled: false, challenge_password: '' }
  it('refuses a new or changed auto-approval without a challenge', () => {
    expect(challengeProblem(form, null)).toBe(NEEDED)
    expect(challengeProblem(form, { ...PROFILE, auto_approve: false })).toBe(NEEDED)
    expect(challengeProblem({ ...form, intune_enabled: false }, { ...PROFILE, intune_enabled: true })).toBe(NEEDED)
  })
  it('accepts a challenge, Intune, the opt-in, or a profile saved so', () => {
    expect(challengeProblem({ ...form, challenge_password: 's' }, null)).toBeNull()
    expect(challengeProblem(form, { ...PROFILE, auto_approve: false, challenge_set: true })).toBeNull()
    expect(challengeProblem({ ...form, intune_enabled: true }, null)).toBeNull()
    expect(challengeProblem(form, null, true)).toBeNull()
    expect(challengeProblem(form, PROFILE)).toBeNull()
  })
})

describe('ScepProfileForm and the challenge', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.getIntuneApps.mockResolvedValue({ data: [] })
    mocks.createProfile.mockResolvedValue({ data: { id: 1 } })
    mocks.updateProfile.mockResolvedValue({ data: PROFILE })
  })

  it('says why under the challenge field and sends nothing, then sends it with a challenge', async () => {
    await fillNew()
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(challengeError()).toBe(NEEDED))
    expect(screen.getByLabelText('scep.challenge')).toHaveAttribute('aria-invalid', 'true')
    expect(mocks.createProfile).not.toHaveBeenCalled()

    fireEvent.change(screen.getByLabelText('scep.challenge'), { target: { value: 'device-secret' } })
    expect(challengeError()).toBeNull()
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(mocks.createProfile).toHaveBeenCalledTimes(1))
    expect(mocks.createProfile.mock.calls[0][0]).toMatchObject({ auto_approve: true, challenge_password: 'device-secret' })
  })

  it('lets the opt-in of the server through', async () => {
    render(<ScepProfileForm profile={null} cas={CAS} templates={[]} noChallengeAllowed onClose={vi.fn()} onSaved={vi.fn()} />)
    fireEvent.change(await screen.findByLabelText('common.name'), { target: { value: 'Devices' } })
    fireEvent.change(screen.getByLabelText('common.certificateAuthority'), { target: { value: '3' } })
    fireEvent.click(screen.getByLabelText('scep.autoApprove'))
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(mocks.createProfile).toHaveBeenCalledTimes(1))
  })

  it('saves a profile saved so before when auto-approval is left as it is', async () => {
    render(<ScepProfileForm profile={PROFILE} cas={CAS} templates={[]} onClose={vi.fn()} onSaved={vi.fn()} />)
    fireEvent.change(await screen.findByLabelText('common.description'), { target: { value: 'kiosks' } })
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(mocks.updateProfile).toHaveBeenCalledTimes(1))
  })

  it('translates the server refusal by its reason', async () => {
    mocks.createProfile.mockRejectedValue(Object.assign(new Error('Auto-approval needs a challenge password'), {
      status: 400, data: { details: { reason: 'scep_challenge_required', field: 'challenge_password' } },
    }))
    render(<ScepProfileForm profile={null} cas={CAS} templates={[]} noChallengeAllowed onClose={vi.fn()} onSaved={vi.fn()} />)
    fireEvent.change(await screen.findByLabelText('common.name'), { target: { value: 'Devices' } })
    fireEvent.change(screen.getByLabelText('common.certificateAuthority'), { target: { value: '3' } })
    fireEvent.click(screen.getByLabelText('scep.autoApprove'))
    fireEvent.submit(document.querySelector('form'))
    await waitFor(() => expect(challengeError()).toBe(NEEDED))
    expect(mocks.showError).toHaveBeenCalledWith(NEEDED)
  })
})
