/**
 * SsoProviderForm: role_mapping keeps strings, accepts objects, lists custom roles.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key,
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
}))

const listRoles = vi.fn(() => Promise.resolve({ data: [{ id: 1, name: 'Cert Ops' }] }))
vi.mock('../../services', () => ({
  ssoService: {
    getSamlCertificates: vi.fn(() => Promise.resolve({ data: [] })),
    getSamlSpInfo: vi.fn(() => Promise.resolve({ data: {} })),
  },
  rolesService: { listRoles: (...a) => listRoles(...a) },
}))

import SsoProviderForm from '../settings/SsoProviderForm'

const PROVIDER = {
  id: 3, name: 'dir', provider_type: 'ldap', ldap_server: 'ldap.example.test', ldap_base_dn: 'dc=x',
  role_mapping: { staff: 'viewer', ops: { role: null, custom_role: 'Cert Ops' }, blank: '' },
}

const submit = async (onSave) => {
  fireEvent.submit(document.querySelector('form'))
  await waitFor(() => expect(onSave).toHaveBeenCalled())
  return onSave.mock.calls[0][0]
}

describe('SsoProviderForm role mapping', () => {
  it('saves string and object entries unchanged and drops empty ones', async () => {
    const onSave = vi.fn()
    render(<SsoProviderForm provider={PROVIDER} onSave={onSave} onCancel={vi.fn()} />)
    await waitFor(() => expect(listRoles).toHaveBeenCalled())
    const payload = await submit(onSave)
    expect(payload.role_mapping).toEqual({ staff: 'viewer', ops: { role: null, custom_role: 'Cert Ops' } })
  })

  it('renders one base-role and one custom-role selector per row', () => {
    render(<SsoProviderForm provider={PROVIDER} onSave={vi.fn()} onCancel={vi.fn()} />)
    expect(screen.getAllByPlaceholderText('e.g., pki-admins')).toHaveLength(3)
    expect(screen.getAllByText('sso.customRole').length).toBeGreaterThan(0)
  })

  it('offers the No access role (#464) as a mapped and a default role', () => {
    render(<SsoProviderForm provider={PROVIDER} onSave={vi.fn()} onCancel={vi.fn()} />)
    const offered = screen.getAllByRole('option', { name: 'common.noAccess', hidden: true })
    // the default role and each of the three mapping rows
    expect(offered.length).toBeGreaterThanOrEqual(4)
    expect(offered.every((o) => o.value === 'none')).toBe(true)
  })

  it('names the empty choices for what the server does with them, apart from No access', () => {
    render(<SsoProviderForm provider={PROVIDER} onSave={vi.fn()} onCancel={vi.fn()} />)
    // no default role: refused without a matching rule, Viewer under a rule without base role
    const none = screen.getAllByRole('option', { name: 'sso.defaultRoleNone', hidden: true })
    expect(none.map((o) => o.value)).toEqual([''])
    // a rule's empty base role gives the provider's default role to a new account
    const byDefault = screen.getAllByRole('option', { name: 'sso.ruleDefaultRole', hidden: true })
    expect(byDefault).toHaveLength(3)
    expect(byDefault.every((o) => o.value === '')).toBe(true)
    expect(screen.queryAllByRole('option', { name: /sso\.(denySignIn|noBaseRole)/, hidden: true })).toHaveLength(0)
  })
})
