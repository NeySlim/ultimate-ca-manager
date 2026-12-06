/** ACME profiles show the validation type of the linked template, read only (#477). */
import { render, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

import ProfilesEditor from '../ProfilesEditor'

const pol = (...oids) => ({ extensions_template: { certificate_policies: oids } })
const templates = [
  { id: 1, name: 'DV TLS', ...pol('2.23.140.1.2.1') },
  { id: 2, name: 'OV TLS', ...pol('1.2.3.4', '2.23.140.1.2.2') },
  { id: 3, name: 'Plain', ...pol('1.2.3.4') },
]
const spec = (template_id) => ({ validity_days: 30, digest: 'sha256', ...(template_id ? { template_id } : {}) })
const rows = () => document.querySelectorAll('.profile-row')

describe('ProfilesEditor validation type', () => {
  it('marks the type of the bound template, and says what ACME proves for OV', () => {
    render(<ProfilesEditor value={{ dv: spec(1), ov: spec(2), plain: spec(3), none: spec() }} onChange={() => {}} templates={templates} />)
    const [dv, ov, plain, none] = rows()
    expect(within(dv).getByTestId('acme-profile-validation-type').textContent).toBe('templates.validation.short.dv')
    expect(within(dv).queryByText('acme.validationTypeNotice')).toBeNull()
    expect(within(ov).getByTestId('acme-profile-validation-type').textContent).toBe('templates.validation.short.ov')
    expect(within(ov).getByText('acme.validationTypeNotice')).toBeTruthy()
    expect(within(plain).queryByTestId('acme-profile-validation-type')).toBeNull()
    expect(within(none).queryByTestId('acme-profile-validation-type')).toBeNull()
  })
})
