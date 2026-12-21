/**
 * The role line of the sign-in test report: a demotion the sync skipped for the last
 * active administrator is said next to the kept role, like a role change.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k), i18n: { language: 'en' } }),
}))

import SignInTestReport from '../SignInTestReport'

const ACCEPTED = {
  verdict: 'accepted', identity: { username: 'root' }, groups: [], role: 'admin', role_change: null,
  account: { outcome: 'open', username: 'root' },
}
const roleLine = () => [...document.querySelectorAll('dl.kv > div.row')].find((r) => r.querySelector('dt')?.textContent === 'sso.signInTestRole')

describe('SignInTestReport role line', () => {
  it('says the last active administrator keeps the role the rule would have changed', () => {
    render(<SignInTestReport report={{ ...ACCEPTED, role_change_skipped: 'last_active_admin', mapped_role: 'viewer' }} formData={{}} />)
    const kept = screen.getByText('sso.signInTestRoleKept {"role":"viewer"}')
    expect(kept).toHaveClass('muted')
    expect(roleLine()).toContainElement(kept)
    expect(roleLine()).toHaveTextContent('admin')
  })

  it('says nothing more when no demotion was skipped', () => {
    render(<SignInTestReport report={{ ...ACCEPTED, role_change_skipped: null, mapped_role: 'admin' }} formData={{}} />)
    expect(screen.queryByText(/sso\.signInTestRoleKept/)).toBeNull()
  })

  it('says nothing for a skip with another reason', () => {
    render(<SignInTestReport report={{ ...ACCEPTED, role_change_skipped: 'other', mapped_role: 'viewer' }} formData={{}} />)
    expect(screen.queryByText(/sso\.signInTestRoleKept/)).toBeNull()
  })

  it('still shows a role change', () => {
    render(<SignInTestReport report={{ ...ACCEPTED, role: 'operator', role_change: ['viewer', 'operator'] }} formData={{}} />)
    expect(screen.getByText('sso.signInTestRoleChange {"from":"viewer","to":"operator"}')).toHaveClass('muted')
    expect(screen.queryByText(/sso\.signInTestRoleKept/)).toBeNull()
  })
})
