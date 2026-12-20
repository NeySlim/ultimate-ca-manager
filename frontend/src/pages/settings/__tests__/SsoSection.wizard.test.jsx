/**
 * The SSO section opens the setup wizard: Configurer on a protocol without a provider (admin:system),
 * Reprendre on a disabled one (write:sso), never on an enabled one; neither before the list is read.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import '../../__tests__/pageRenderingSetup.jsx'
import SsoSection from '../SsoSection'

const can = (...granted) => (p) => granted.includes(p)
const PROVIDERS = [
  { id: 1, provider_type: 'ldap', name: 'corp-ldap', enabled: true },
  { id: 2, provider_type: 'saml', name: 'corp-saml', enabled: false },
]

const draw = ({ perm = can('admin:system', 'write:sso'), ready = true } = {}) => {
  const handleSsoWizard = vi.fn()
  render(
    <MemoryRouter>
      <SsoSection ssoProviders={PROVIDERS} ssoLoading={false} ssoReady={ready} handleSsoWizard={handleSsoWizard}
        handleSsoEdit={vi.fn()} handleSsoToggle={vi.fn()} handleSsoTest={vi.fn()} setSsoConfirmDelete={vi.fn()} hasPermission={perm} />
    </MemoryRouter>,
  )
  return handleSsoWizard
}
const row = (name) => screen.getByText(name).closest('li')

describe('SSO section and the setup wizard', () => {
  it('Configure opens the wizard with admin:system, not without', () => {
    const open = draw()
    fireEvent.click(within(row('sso.oauth2')).getByRole('button', { name: 'sso.configure' }))
    expect(open).toHaveBeenCalledWith('oauth2')
    document.body.innerHTML = ''
    draw({ perm: can('write:sso') })
    expect(within(row('sso.oauth2')).queryByRole('button', { name: 'sso.configure' })).toBeNull()
  })

  it('Resume shows on a disabled provider with write:sso, never on an enabled one', () => {
    const open = draw({ perm: can('write:sso') })
    fireEvent.click(within(row('sso.saml')).getByRole('button', { name: 'sso.wizard.resume' }))
    expect(open).toHaveBeenCalledWith('saml', PROVIDERS[1])
    expect(within(row('sso.ldap')).queryByRole('button', { name: 'sso.wizard.resume' })).toBeNull()
    expect(within(row('sso.ldap')).getByRole('button', { name: 'common.edit' })).toBeInTheDocument()
    document.body.innerHTML = ''
    draw({ perm: can('admin:system') })
    expect(within(row('sso.saml')).queryByRole('button', { name: 'sso.wizard.resume' })).toBeNull()
  })

  it('buttons are disabled while the list loads', () => {
    const open = draw({ ready: false })
    const configure = within(row('sso.oauth2')).getByRole('button', { name: 'sso.configure' })
    const resume = within(row('sso.saml')).getByRole('button', { name: 'sso.wizard.resume' })
    expect(configure).toBeDisabled()
    expect(resume).toBeDisabled()
    fireEvent.click(configure)
    fireEvent.click(resume)
    expect(open).not.toHaveBeenCalled()
  })
})
