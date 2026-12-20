/**
 * Settings keeps where the SSO setup wizard stood: closing keeps it, reopening on the provider it saved
 * resumes there, a page reloaded resumes a disabled provider at the exchange step, every close reads
 * the providers again. The section and the wizard are stubbed: the test drives their callbacks.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, act, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../settings/SsoSection', () => ({
  default: ({ ssoProviders, ssoReady, handleSsoWizard }) => <>
    <span data-testid="sso-ready">{String(ssoReady)}</span>
    <button disabled={!ssoReady} onClick={() => handleSsoWizard('oauth2')}>configure-oidc</button>
    {ssoProviders.filter((p) => !p.enabled).map((p) => (
      <button key={p.id} disabled={!ssoReady} onClick={() => handleSsoWizard(p.provider_type, p)}>resume-{p.name}</button>
    ))}
  </>,
}))
vi.mock('../settings/sso/SsoSetupWizard', () => ({
  default: ({ type, resume, onResume, onClose, onFullForm }) => <div data-testid="wizard">
    <span data-testid="wizard-resume">{JSON.stringify({ type, ...resume })}</span>
    <button onClick={() => onResume({ providerId: 7, type: 'oauth2' })}>created</button>
    <button onClick={() => onResume({ step: 2, report: { stage: 'account' } })}>to-trial</button>
    <button onClick={onClose}>close-wizard</button>
    <button onClick={() => onFullForm('saml', null)}>full-form</button>
  </div>,
}))

import './pageRenderingSetup.jsx'
import SettingsPage from '../SettingsPage'
import { ssoService } from '../../services'

const DISABLED = { id: 7, name: 'Corp IdP', provider_type: 'oauth2', enabled: false }

const open = () => render(<MemoryRouter initialEntries={['/settings?tab=sso']}><SettingsPage /></MemoryRouter>)
const click = async (name) => { await act(async () => { screen.getByText(name).click() }) }
const resumed = () => JSON.parse(screen.getByTestId('wizard-resume').textContent)

describe('SettingsPage and the SSO setup wizard', () => {
  let list
  beforeEach(() => {
    list = []
    ssoService.getProviders = vi.fn(() => Promise.resolve({ data: list }))
  })

  it('the resume survives closing ; after a reload a disabled provider of the type resumes at step 2 ; every close reloads the providers', async () => {
    open()
    await waitFor(() => expect(screen.getByTestId('sso-ready')).toHaveTextContent('true'))
    await click('configure-oidc')
    expect(resumed()).toEqual({ type: 'oauth2', step: 0 })
    await click('created')
    await click('to-trial')
    // The provider now exists, disabled: closing reads the list again
    list = [DISABLED]
    const reads = ssoService.getProviders.mock.calls.length
    await click('close-wizard')
    expect(screen.queryByTestId('wizard')).toBeNull()
    await waitFor(() => expect(ssoService.getProviders.mock.calls.length).toBe(reads + 1))
    // Reopened on the provider it saved: where it stood, the report kept
    await screen.findByText('resume-Corp IdP')
    await click('resume-Corp IdP')
    expect(resumed()).toEqual({ type: 'oauth2', providerId: 7, step: 2, report: { stage: 'account' } })
    await click('close-wizard')
    await waitFor(() => expect(ssoService.getProviders.mock.calls.length).toBe(reads + 2))
  })

  it('after a reload, a disabled provider of the type resumes at the exchange step', async () => {
    list = [DISABLED]
    open()
    await screen.findByText('resume-Corp IdP')
    await click('resume-Corp IdP')
    expect(resumed()).toEqual({ type: 'oauth2', providerId: 7, step: 1 })
  })

  it('waits for a good read of the providers before opening the wizard', async () => {
    ssoService.getProviders = vi.fn(() => Promise.reject(new Error('busy')))
    open()
    await waitFor(() => expect(ssoService.getProviders).toHaveBeenCalled())
    await act(async () => {})
    expect(screen.getByTestId('sso-ready')).toHaveTextContent('false')
    expect(screen.getByText('configure-oidc')).toBeDisabled()
  })

  it('the full form link closes the wizard and opens the creation form of the type', async () => {
    open()
    await waitFor(() => expect(screen.getByTestId('sso-ready')).toHaveTextContent('true'))
    await click('configure-oidc')
    await click('full-form')
    expect(screen.queryByTestId('wizard')).toBeNull()
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })
})
