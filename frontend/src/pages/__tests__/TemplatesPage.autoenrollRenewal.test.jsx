/**
 * Autoenrollment template too short to renew: the editor warns when the renewal period the XCEP
 * policy announces (20% of the validity) is not above 8 hours, and still saves.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import i18next from 'i18next'
import en from '../../i18n/locales/en.json'

const real = i18next.createInstance()
await real.init({ lng: 'en', resources: { en: { translation: en } }, interpolation: { escapeValue: false } })

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, values) => real.t(key, values), i18n: { language: 'en', on: vi.fn(), off: vi.fn() } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../services/apiClient', () => {
  const answer = () => Promise.resolve({ data: [] })
  return {
    apiClient: { get: vi.fn(answer), post: vi.fn(answer), put: vi.fn(answer), delete: vi.fn(answer),
      patch: vi.fn(answer), upload: vi.fn(answer), request: vi.fn(answer), setCsrfToken: vi.fn(), clearCsrfToken: vi.fn() },
    buildQueryString: vi.fn().mockReturnValue(''),
    createCRUDService: () => ({ getAll: vi.fn(answer), getById: vi.fn(answer), create: vi.fn(answer),
      update: vi.fn(answer), delete: vi.fn(answer) }),
  }
})

vi.mock('../../services/eku.service', () => ({
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
}))

import { TemplateForm } from '../TemplatesPage'
import { xcepRenewalPeriodSeconds, autoenrollRenewalTooShort } from '../../lib/xcepRenewal'
import renewalFixture from '../../lib/__fixtures__/xcepRenewal.json'

const template = (fields) => ({
  id: 9, name: 'Machine', template_type: 'vpn_client', key_type: 'RSA-2048', digest: 'sha256',
  validity_days: 1, dn_template: {}, extensions_template: { extended_key_usage: ['clientAuth'] }, ...fields,
})
const warning = () => screen.queryByTestId('autoenroll-renewal-too-short')
const validity = () => screen.getByLabelText(en.templates.defaultValidity)

describe('renewal period announced by the XCEP policy', () => {
  // Same fixture as backend/tests/test_xcep_policy.py, which reads it from the served policy.
  it.each(Object.entries(renewalFixture))('validity %s days: %i s, as the policy serves it', (days, seconds) => {
    expect(xcepRenewalPeriodSeconds(days === 'null' ? null : Number(days))).toBe(seconds)
  })

  it('is 20% of the validity, 397 days when none is set, as policy_builder computes it', () => {
    expect(xcepRenewalPeriodSeconds(1)).toBe(17280)
    expect(xcepRenewalPeriodSeconds(2)).toBe(34560)
    expect(xcepRenewalPeriodSeconds(0)).toBe(Math.trunc(397 * 86400 * 0.2))
    expect(xcepRenewalPeriodSeconds(null)).toBe(Math.trunc(397 * 86400 * 0.2))
  })

  it('is too short at 8 hours or less, for an autoenrollment template only', () => {
    expect(autoenrollRenewalTooShort({ autoenroll_enabled: true, validity_days: 1 })).toBe(true)
    expect(autoenrollRenewalTooShort({ autoenroll_enabled: true, validity_days: 2 })).toBe(false)
    expect(autoenrollRenewalTooShort({ autoenroll_enabled: false, validity_days: 1 })).toBe(false)
  })
})

describe('TemplateForm autoenrollment renewal warning', () => {
  it('warns on a one-day autoenrollment template, with the period and Microsoft\'s rule', () => {
    render(<TemplateForm template={template({ autoenroll_enabled: true })} onSubmit={vi.fn()} onCancel={() => {}} />)
    const note = warning()
    expect(note).not.toBeNull()
    expect(note.textContent).toContain('4.8 h')
    expect(note.textContent).toContain('more than 8 hours and less than 20%')
    expect(note.textContent).toContain('renewing the certificates of this template')
    // UCM announces exactly 20%: the text must not present that as the period Microsoft refuses.
    expect(note.textContent).not.toContain('20% of its validity')
    expect(note.textContent).not.toContain('—')
  })

  it('appears when autoenrollment is switched on, and goes once the validity reaches 2 days', () => {
    render(<TemplateForm template={template({})} onSubmit={vi.fn()} onCancel={() => {}} />)
    expect(warning()).toBeNull()
    fireEvent.click(screen.getByLabelText(en.templates.autoenrollEnabled))
    expect(warning()).not.toBeNull()
    fireEvent.change(validity(), { target: { value: '2' } })
    expect(warning()).toBeNull()
  })

  it('does not block the save', async () => {
    const onSubmit = vi.fn()
    render(<TemplateForm template={template({ autoenroll_enabled: true })} onSubmit={onSubmit} onCancel={() => {}} />)
    expect(warning()).not.toBeNull()
    fireEvent.click(screen.getByRole('button', { name: real.t('common.update') }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalled())
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ autoenroll_enabled: true, validity_days: 1 })
  })
})
