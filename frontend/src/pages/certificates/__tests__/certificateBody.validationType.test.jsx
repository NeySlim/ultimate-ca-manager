/** The inspector's heading marks the CA/Browser Forum validation type beside the state (#477). */
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

const certs = vi.hoisted(() => ({ getById: vi.fn(), rename: vi.fn(), delete: vi.fn(), export: vi.fn() }))
const stable = vi.hoisted(() => ({
  i18n: { t: (key, o) => (o?.oid ? `${key}:${o.label}/${o.oid}` : key), i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} } },
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false }),
  useInspector: () => ({ closeEntity: () => {}, setEntityData: () => {}, openEntity: () => {} }),
}))
vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: ['read:certificates'] }) }))
vi.mock('../../../services', () => ({
  certificatesService: certs,
  casService: { getById: vi.fn(), delete: vi.fn(), export: vi.fn() },
  userCertificatesService: { getById: vi.fn(), delete: vi.fn(), export: vi.fn() },
  truststoreService: { getById: vi.fn(), delete: vi.fn() },
}))

import { renderCertificateBody } from '../../../test/certificateBody'
import { ValidationTypeMark } from '../ValidationTypeMark'

describe('validation type in the inspector heading', () => {
  it('shows the short name, the full name and OID in its tooltip', async () => {
    certs.getById.mockResolvedValue({ data: { id: 4, common_name: 'ev.example.com', status: 'valid', validation_type: 'ev' } })
    renderCertificateBody(4)
    const mark = await screen.findByTestId('validation-type-badge')
    expect(mark.firstChild.textContent).toBe('templates.validation.short.ev')
    expect(mark).toHaveAttribute('title', 'certificates.validationTypeHint:templates.validation.types.ev/2.23.140.1.1')
    // Read as text by a screen reader too, not only seen
    expect(mark.textContent).toContain('2.23.140.1.1')
    // Its name without the short one the mark already reads
    expect(mark.querySelector('.sr-only').textContent).toBe(' (certificates.validationTypeHint:templates.validation.names.ev/2.23.140.1.1)')
  })

  it.each([[null], [undefined], ['conflict'], ['xv']])('draws nothing for %s', (kind) => {
    const { container } = render(<ValidationTypeMark item={{ validation_type: kind }} t={(k) => k} />)
    expect(container.firstChild).toBeNull()
  })
})
