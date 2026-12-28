/** Revoking the superseded certificates says how many the server revoked, and how many a policy holds. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const said = vi.hoisted(() => ({ showSuccess: vi.fn(), showWarning: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, opts) => (opts?.count === undefined ? key : `${key}:${opts.count}`), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => said }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ canWrite: () => true }) }))
vi.mock('../ConfigTab', () => ({
  default: ({ onRevokeSupersededChange, onToggleRevokeOnRenewal }) => (
    <>
      <button type="button" onClick={() => onRevokeSupersededChange(true)}>pick</button>
      <button type="button" onClick={() => onToggleRevokeOnRenewal(true)}>turn on</button>
    </>
  ),
}))

import ServerSettingsView from '../server/ServerSettingsView'
import { acmeService, casService, templatesService } from '../../../services'

describe('the revocation of superseded certificates', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    casService.getAll = vi.fn().mockResolvedValue({ data: [] })
    templatesService.getAll = vi.fn().mockResolvedValue({ data: [] })
  })

  it.each([
    [{ revoked_count: 2, held_count: 1 }, ['acme.supersededRevoked:2'], ['acme.supersededHeld:1']],
    [{ revoked_count: 0, held_count: 3 }, [], ['acme.supersededHeld:3']],
    [{ revoked_count: 3, held_count: 0 }, ['acme.supersededRevoked:3'], []],
  ])('%j', async (data, successes, warnings) => {
    acmeService.updateSettings = vi.fn().mockResolvedValue({ data })
    render(<ServerSettingsView settings={{ revoke_on_renewal: false, superseded_count: 3 }} onSaved={async () => {}} />)
    fireEvent.click(await screen.findByText('pick'))
    fireEvent.click(screen.getByText('turn on'))
    fireEvent.click(await screen.findByText('acme.revokeSupersededConfirmAction:3'))
    await waitFor(() => expect(said.showSuccess.mock.calls.length + said.showWarning.mock.calls.length).toBeGreaterThan(0))
    expect(said.showSuccess.mock.calls.map(([text]) => text)).toEqual(successes)
    expect(said.showWarning.mock.calls.map(([text]) => text)).toEqual(warnings)
  })
})
