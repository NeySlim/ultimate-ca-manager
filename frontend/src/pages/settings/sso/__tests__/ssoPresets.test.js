/** The presets of the SSO form and of the setup assistant, one module for both. */
import { createElement as h } from 'react'
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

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
  ssoService: {},
  rolesService: { listRoles: vi.fn(() => Promise.resolve({ data: [] })) },
}))
// The form must read the module: a value changed here shows in what it sends
vi.mock('../ssoPresets', async (importOriginal) => {
  const real = await importOriginal()
  const google = { ...real.OAUTH2_PRESETS.google, fields: { ...real.OAUTH2_PRESETS.google.fields, oauth2_issuer: 'https://changed.example' } }
  const LDAP_DIRECTORY_PRESETS = { ...real.LDAP_DIRECTORY_PRESETS, ad: (prev) => ({ ...real.LDAP_DIRECTORY_PRESETS.ad(prev), ldap_email_attr: 'changedMail' }) }
  return {
    ...real,
    OAUTH2_PRESETS: { ...real.OAUTH2_PRESETS, google },
    LDAP_DIRECTORY_PRESETS,
    applyLdapDirectory: (data, value) => ({ ...data, _directoryType: value, ...(LDAP_DIRECTORY_PRESETS[value] ? LDAP_DIRECTORY_PRESETS[value](data) : {}) }),
    applyOAuth2Preset: (data, previous, next) => {
      const out = real.applyOAuth2Preset(data, previous, next)
      return next === 'google' ? { ...out, oauth2_issuer: google.fields.oauth2_issuer } : out
    },
  }
})

import SsoProviderForm from '../../SsoProviderForm'
import { composeEntraUrls, entraTemplates, isTenantGuid, OAUTH2_PRESETS } from '../ssoPresets'

const GUID = '72F988BF-86F1-41AF-91AB-2D7CD011DB47'

const sent = (type, pick) => {
  const onSave = vi.fn()
  render(h(SsoProviderForm, { forcedType: type, onSave, onCancel: vi.fn() }))
  pick()
  fireEvent.submit(document.querySelector('form'))
  return onSave.mock.calls[0][0]
}

describe('ssoPresets', () => {
  it('Entra preset composes the three URLs from a GUID tenant and refuses a domain', () => {
    const urls = composeEntraUrls(GUID)
    const tenant = GUID.toLowerCase()
    expect(urls).toEqual({
      oauth2_auth_url: `https://login.microsoftonline.com/${tenant}/oauth2/v2.0/authorize`,
      oauth2_token_url: `https://login.microsoftonline.com/${tenant}/oauth2/v2.0/token`,
      oauth2_issuer: `https://login.microsoftonline.com/${tenant}/v2.0`,
    })
    for (const bad of ['contoso.onmicrosoft.com', 'common', 'organizations', '', null, `${GUID}x`]) {
      expect(composeEntraUrls(bad)).toBeNull()
      expect(isTenantGuid(bad)).toBe(false)
    }
    expect(Object.values(entraTemplates()).every((v) => v.includes('{tenant}'))).toBe(true)
    expect(entraTemplates().oauth2_issuer).toBe(OAUTH2_PRESETS.azure.fields.oauth2_issuer)
  })

  it('presets are the form\'s presets', () => {
    const oidc = sent('oauth2', () => fireEvent.click(screen.getByText('sso.oauthProviders.google')))
    expect(oidc.oauth2_issuer).toBe('https://changed.example')
  })

  it('the directory presets are the form\'s too', () => {
    const ldap = sent('ldap', () => fireEvent.change(document.getElementById('sso-ldap-directory'), { target: { value: 'ad' } }))
    expect(ldap.ldap_email_attr).toBe('changedMail')
    expect(ldap.ldap_user_filter).toBe('(sAMAccountName={username})')
  })
})
