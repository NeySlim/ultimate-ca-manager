/**
 * Pinned subject fields of a template: the X.520 name and token of each attribute, as the
 * subject fields above them, in every language, never a title-cased name of their own.
 */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup } from '@testing-library/react'
import i18next from 'i18next'

const LOCALES = ['de', 'en', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const resources = Object.fromEntries(await Promise.all(LOCALES.map(async (code) =>
  [code, { translation: (await import(`../../i18n/locales/${code}.json`)).default }])))
const real = i18next.createInstance()
await real.init({ lng: 'en', fallbackLng: false, resources, interpolation: { escapeValue: false } })

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, values) => real.t(key, values), i18n: { language: real.language, on: vi.fn(), off: vi.fn() } }),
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

const template = { id: 7, name: 'Pinned', template_type: 'web_server', key_type: 'RSA-2048', digest: 'sha256',
  validity_days: 90, dn_template: {}, extensions_template: {}, pinned_subject_fields: {} }
const FIELDS = [['c', 'country', 'C'], ['st', 'state', 'ST'], ['l', 'locality', 'L'], ['o', 'organization', 'O'], ['ou', 'orgUnit', 'OU']]
const labelOf = (id) => document.querySelector(`label[for="${id}"]`)?.textContent.trim()

afterEach(async () => { cleanup(); await real.changeLanguage('en') })

describe('TemplateForm pinned subject fields', () => {
  it('names each pinned field by its attribute and token in English', () => {
    render(<TemplateForm template={template} onSubmit={vi.fn()} onCancel={() => {}} />)
    expect(FIELDS.map(([id]) => labelOf(`tpl-pin-${id}`))).toEqual([
      'Pinned: Country (C)', 'Pinned: State or province (ST)', 'Pinned: Locality (L)',
      'Pinned: Organization (O)', 'Pinned: Organizational unit (OU)',
    ])
  })

  for (const code of LOCALES) {
    it(`carries the subject field's own label and token in ${code}`, async () => {
      await real.changeLanguage(code)
      render(<TemplateForm template={template} onSubmit={vi.fn()} onCancel={() => {}} />)
      const { pinnedField } = resources[code].translation.templates
      // Translated, not the English prefix copied over
      if (code !== 'en') expect(pinnedField).not.toBe(resources.en.translation.templates.pinnedField)
      for (const [id, attr, token] of FIELDS) {
        const pinned = labelOf(`tpl-pin-${id}`)
        expect(pinned).toBe(pinnedField.replace('{{field}}', `${resources[code].translation.common[attr]} (${token})`))
        expect(pinned).not.toMatch(/—/)
      }
    })
  }
})
