/**
 * The line under a tool's run button says where its outcome shows: it stays in view whatever its
 * length in a language, and no « ? » beside the button shares the button's name.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import en from '../../i18n/locales/en.json'

const LONG = 'The outcome of the tool shows here, under its button, once it has run. Nothing you paste or pick is saved by this page.'
const i18n = vi.hoisted(() => ({ en: null }))
vi.mock('react-i18next', () => {
  const lookup = (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), i18n.en)
  const t = (key, opts) => {
    const vars = typeof opts === 'object' && opts ? opts : {}
    const template = lookup(key)
    if (typeof template !== 'string') return key
    return template.replace(/\{\{(\w+)\}\}/g, (_m, name) => (vars[name] ?? `{{${name}}}`))
  }
  return {
    useTranslation: () => ({ t, i18n: { language: 'en' } }),
    Trans: ({ children }) => children,
    initReactI18next: { type: '3rdParty', init: () => {} },
  }
})
i18n.en = { ...en, tools: { ...en.tools, runHint: LONG } }

vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false, isDesktop: true }),
}))
vi.mock('../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }) }))
vi.mock('../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: () => true }) }))
vi.mock('../../services', () => ({ toolsService: {} }))

import CertificateToolsPage from '../CertificateToolsPage'

describe('a tool run button', () => {
  it('keeps where the outcome shows in view, without a « ? » named after the tool', () => {
    render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
    fireEvent.click(screen.getByRole('link', { name: en.tools.converter }))
    expect(screen.getByText(LONG).closest('.help-tip')).toBeNull()
    expect(screen.getAllByRole('button', { name: new RegExp(en.tools.convert, 'i') })).toHaveLength(1)
  })
})
