/**
 * The SSO form and the setup assistant build a provider from one module: the form's initial
 * values and the body it sends are those of `initialSsoForm` and `ssoPayload`.
 */
import { createElement as h } from 'react'
import { describe, it, expect, vi } from 'vitest'
import { render, fireEvent } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
}))
vi.mock('../../../../services', () => ({
  ssoService: {
    getSamlCertificates: vi.fn(() => Promise.resolve({ data: [] })),
    getSamlSpInfo: vi.fn(() => Promise.resolve({ data: null })),
  },
  rolesService: { listRoles: vi.fn(() => Promise.resolve({ data: [] })) },
}))

import SsoProviderForm from '../../SsoProviderForm'
import { initialSsoForm, ssoPayload, SSO_SECRET_TARGETS } from '../ssoProviderPayload'

const PROVIDERS = {
  oauth2: {
    id: 1, name: 'Corp OIDC', provider_type: 'oauth2', enabled: false, default_role: '',
    oauth2_client_id: 'cid', oauth2_client_secret: '***', oauth2_auth_url: 'https://idp.example/auth',
    oauth2_token_url: 'https://idp.example/token', oauth2_scopes: ['openid', 'email'],
    oauth2_tenants: ['11111111-2222-3333-4444-555555555555'], oauth2_role_tenants: [],
    oauth2_issuer: 'https://idp.example', attribute_mapping: { email: 'email', '': 'x' },
    role_mapping: { admins: 'admin', blank: '' },
  },
  saml: {
    id: 2, name: 'Corp SAML', provider_type: 'saml', enabled: true, default_role: 'viewer',
    saml_entity_id: 'https://idp.example/saml', saml_sso_url: 'https://idp.example/sso',
    saml_certificate: 'PEM', saml_ca_bundle: true, role_mapping: { ops: { role: 'operator', custom_role: 'Ops' } },
  },
  ldap: {
    id: 3, name: 'Corp LDAP', provider_type: 'ldap', enabled: false, default_role: 'auditor',
    ldap_server: 'dc.example.test', ldap_port: 636, ldap_use_ssl: true, ldap_bind_dn: 'cn=svc',
    ldap_bind_password: '***', ldap_base_dn: 'dc=example', ldap_required_groups: '["pki", "ops"]',
  },
}

const submitted = (provider, forcedType) => {
  const onSave = vi.fn()
  const { unmount } = render(h(SsoProviderForm, { provider, forcedType, onSave, onCancel: vi.fn() }))
  fireEvent.submit(document.querySelector('form'))
  unmount()
  return onSave.mock.calls[0][0]
}

describe('ssoProviderPayload', () => {
  it.each(['oauth2', 'saml', 'ldap'])('initialSsoForm and ssoPayload reproduce the form\'s payload (%s)', (type) => {
    expect(submitted(PROVIDERS[type])).toEqual(ssoPayload(initialSsoForm(PROVIDERS[type])))
    expect(submitted(null, type)).toEqual(ssoPayload(initialSsoForm(null, type)))
  })

  it('sends scopes and tenants as lists, required groups as a list or null, no empty bundle or row', () => {
    const oidc = ssoPayload(initialSsoForm(PROVIDERS.oauth2))
    expect(oidc.oauth2_scopes).toEqual(['openid', 'email'])
    expect(oidc.oauth2_tenants).toEqual(['11111111-2222-3333-4444-555555555555'])
    expect(oidc.oauth2_role_tenants).toEqual([])
    expect(oidc).not.toHaveProperty('oauth2_ca_bundle')
    expect(oidc.attribute_mapping).toEqual({ email: 'email' })
    expect(oidc.role_mapping).toEqual({ admins: 'admin' })
    const ldap = ssoPayload(initialSsoForm(PROVIDERS.ldap))
    expect(ldap.ldap_required_groups).toEqual(['pki', 'ops'])
    expect(ldap).not.toHaveProperty('oauth2_tenants')
    expect(ldap).not.toHaveProperty('_directoryType')
    expect(ssoPayload(initialSsoForm(null, 'ldap')).ldap_required_groups).toBeNull()
    const saml = ssoPayload(initialSsoForm(PROVIDERS.saml))
    expect(saml).not.toHaveProperty('saml_ca_bundle')
    expect(saml.role_mapping).toEqual({ ops: { role: 'operator', custom_role: 'Ops' } })
  })

  it('starts a new provider safe: disabled, Viewer by default, StartTLS on; a saved one as saved', () => {
    const fresh = initialSsoForm(null, 'ldap')
    expect(fresh).toMatchObject({ enabled: false, default_role: 'viewer', ldap_start_tls: true, provider_type: 'ldap' })
    expect(initialSsoForm(PROVIDERS.oauth2).default_role).toBe('')
    expect(initialSsoForm(PROVIDERS.ldap).ldap_start_tls).toBe(false)
    expect(initialSsoForm(PROVIDERS.ldap).ldap_bind_password).toBe('')
  })

  it('names each saved secret with the fields it goes to', () => {
    expect(SSO_SECRET_TARGETS.ldap[0]).toBe('ldap_bind_password')
    expect(SSO_SECRET_TARGETS.ldap[1]).toContain('ldap_server')
    expect(SSO_SECRET_TARGETS.oauth2[0]).toBe('oauth2_client_secret')
    expect(SSO_SECRET_TARGETS.oauth2[1]).toContain('oauth2_auth_url')
    expect(SSO_SECRET_TARGETS.saml).toBeUndefined()
  })
})
