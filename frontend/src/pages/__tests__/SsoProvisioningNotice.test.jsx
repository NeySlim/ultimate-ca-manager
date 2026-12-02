/**
 * The provisioning notice names the default role as the role picker does: 'none' is « No access ».
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts ? `${key} ${JSON.stringify(opts)}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
}))

import ProvisioningNotice from '../settings/sso/ProvisioningNotice'

describe('the provisioning notice without a rule', () => {
  it('names the role none as No access', () => {
    render(<ProvisioningNotice formData={{ default_role: 'none', role_mapping: {} }} />)
    expect(screen.getByRole('status')).toHaveTextContent('sso.provisioningNoRulesNotice {"role":"common.noAccess"}')
  })

  it('names another role by its common key', () => {
    render(<ProvisioningNotice formData={{ default_role: 'viewer', role_mapping: {} }} />)
    expect(screen.getByRole('status')).toHaveTextContent('sso.provisioningNoRulesNotice {"role":"common.viewer"}')
  })
})
