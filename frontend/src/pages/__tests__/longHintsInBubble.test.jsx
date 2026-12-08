/**
 * The long explanations of the template editor and of the issue form wait in a « ? » bubble beside
 * their label or section title, in the real English words; the control still names them by
 * aria-describedby, and a short hint stays under its field.
 */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import i18next from 'i18next'
import en from '../../i18n/locales/en.json'

const real = i18next.createInstance()
await real.init({ lng: 'en', fallbackLng: false, resources: { en: { translation: en } }, interpolation: { escapeValue: false } })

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
import { IssueCertificateForm } from '../certificates/IssueCertificateForm'

afterEach(cleanup)

const tpl = en.templates
const helpFor = (label) => screen.getByRole('button', { name: `Help: ${label}` })
const describedText = (el) => (el.getAttribute('aria-describedby') || '').split(' ').map((id) => document.getElementById(id)?.textContent).join(' ')

describe('template editor', () => {
  const template = { id: 7, name: 'T', template_type: 'web_server', key_type: 'RSA-2048', digest: 'sha256',
    validity_days: 90, dn_template: {}, extensions_template: {}, pinned_subject_fields: {} }

  it('puts the enrolment explanations in bubbles the controls still read', () => {
    render(<TemplateForm template={template} onSubmit={vi.fn()} onCancel={() => {}} />)
    const auto = screen.getByRole('checkbox', { name: tpl.autoenrollEnabled })
    expect(helpFor(tpl.autoenrollEnabled)).toHaveAttribute('aria-expanded', 'false')
    expect(describedText(auto)).toContain(tpl.autoenrollEnabledDescription)
    const group = screen.getByLabelText(tpl.allowedAdGroup)
    expect(helpFor(tpl.allowedAdGroup)).toBeInTheDocument()
    expect(describedText(group)).toContain(tpl.allowedAdGroupDescription)
    // the pinned fields' introduction sits beside the section title, the section keeps its name
    const pinned = screen.getByRole('group', { name: tpl.pinnedSubjectFields })
    expect(describedText(pinned)).toContain(tpl.pinnedSubjectFieldsDescription.slice(0, 40))
    expect(helpFor(tpl.pinnedSubjectFields)).toBeInTheDocument()
    // no long paragraph is drawn under a field any more
    expect([...document.querySelectorAll('.template-form small')].map((s) => s.textContent)).not.toContain(tpl.pinnedSubjectFieldsDescription)
  })

  it('keeps in view what UCM does not check and what it refuses', () => {
    render(<TemplateForm template={template} onSubmit={vi.fn()} onCancel={() => {}} />)
    for (const warning of [tpl.validation.notice, tpl.enforceSanTypesDescription]) {
      expect(screen.getByText(warning).closest('.help-tip')).toBeNull()
    }
    expect(describedText(screen.getByRole('checkbox', { name: tpl.enforceSanTypes }))).toContain(tpl.enforceSanTypesDescription)
    expect(screen.queryByRole('button', { name: `Help: ${tpl.validation.title}` })).toBeNull()
    expect(screen.queryByRole('button', { name: `Help: ${tpl.enforceSanTypes}` })).toBeNull()
  })

  it('opens a bubble from the keyboard and closes it with Escape', () => {
    render(<TemplateForm template={template} onSubmit={vi.fn()} onCancel={() => {}} />)
    const btn = helpFor(tpl.pinnedSubjectFields)
    fireEvent.focus(btn)
    expect(btn).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText(tpl.pinnedSubjectFieldsDescription)).toHaveClass('open')
    fireEvent.keyDown(btn, { key: 'Escape' })
    expect(btn).toHaveAttribute('aria-expanded', 'false')
  })
})

describe('issue form', () => {
  const CAS = [{ id: 3, descr: 'Services CA', has_private_key: true }]
  const t = (key, values) => real.t(key, values)

  it('the common name explanation of a server certificate goes in the bubble, a short hint stays under its field', () => {
    render(<IssueCertificateForm cas={CAS} onCancel={() => {}} onSubmit={vi.fn()} t={t} />)
    const issue = en.certificates.issueForm
    const cn = screen.getByLabelText(`${en.common.commonName} (CN)`)
    expect(helpFor(`${en.common.commonName} (CN)`)).toBeInTheDocument()
    expect(describedText(cn)).toContain(issue.cnHint)
    const description = screen.getByLabelText(new RegExp(`^${issue.description}`))
    expect(describedText(description)).toContain(issue.descriptionHint)
    expect(screen.getByText(issue.descriptionHint).tagName).toBe('SMALL')
  })
})
