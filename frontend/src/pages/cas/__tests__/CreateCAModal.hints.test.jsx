/**
 * Create a CA in the real English words: the long explanations (compliance profile, CA/Browser
 * Forum mode, name constraints) wait in « ? » bubbles their controls still read; the short ones and
 * the named URLs, which cannot be undone, stay under their field.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import i18next from 'i18next'
import en from '../../../i18n/locales/en.json'

const real = i18next.createInstance()
await real.init({ lng: 'en', fallbackLng: false, resources: { en: { translation: en } }, interpolation: { escapeValue: false } })

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key, values) => real.t(key, values) }) }))
vi.mock('../../../services', () => ({
  casService: { create: vi.fn() },
  hsmService: { getProviders: vi.fn().mockResolvedValue({ data: [] }), getSigningKeys: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }) }))
vi.mock('../../../hooks', () => ({ useWebSocket: () => ({ muteToasts: vi.fn() }) }))

import { CreateCAModal } from '../CreateCAModal'

const helpFor = (label) => screen.getByRole('button', { name: `Help: ${label}` })
const describedText = (el) => (el.getAttribute('aria-describedby') || '').split(' ').map((id) => document.getElementById(id)?.textContent).join(' ')

describe('Create a CA, long hints in bubbles', () => {
  it('the compliance profile and the CA/Browser Forum mode explain themselves from a « ? »', async () => {
    render(<CreateCAModal open onClose={vi.fn()} cas={[]} onSuccess={vi.fn()} />)
    const profile = await screen.findByLabelText(en.cas.complianceProfile)
    expect(helpFor(en.cas.complianceProfile)).toBeInTheDocument()
    expect(describedText(profile)).toContain(en.cas.complianceProfileHelp)
    const cabf = screen.getByRole('checkbox', { name: en.cas.cabf.createRoot })
    expect(describedText(cabf)).toContain(en.cas.cabf.createRootHint)
    expect(helpFor(en.cas.cabf.createRoot)).toBeInTheDocument()
  })

  it('the name constraints and the named URLs keep their names and read their bubbles', async () => {
    render(<CreateCAModal open onClose={vi.fn()} cas={[]} onSuccess={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: en.cas.advancedConstraints }))
    await waitFor(() => expect(screen.getByRole('group', { name: en.cas.nameConstraintsPermitted })).toBeInTheDocument())
    const permitted = screen.getByRole('group', { name: en.cas.nameConstraintsPermitted })
    expect(describedText(permitted)).toContain(en.cas.nameConstraintsPermittedHint)
    const named = screen.getByRole('checkbox', { name: en.cas.namedUrls })
    expect(describedText(named)).toContain(en.cas.namedUrlsHint)
    // It says it cannot be undone: in view under the box, never behind a « ? »
    expect(screen.getByText(en.cas.namedUrlsHint).closest('.help-tip')).toBeNull()
    expect(screen.queryByRole('button', { name: `Help: ${en.cas.namedUrls}` })).toBeNull()
  })

  it('an external CA reads its long hint from the type field', async () => {
    render(<CreateCAModal open onClose={vi.fn()} cas={[]} onSuccess={vi.fn()} />)
    const type = await screen.findByLabelText(en.common.type)
    fireEvent.change(type, { target: { value: 'external' } })
    expect(helpFor(en.common.type)).toBeInTheDocument()
    expect(describedText(screen.getByLabelText(en.common.type))).toContain(en.cas.create.externalHint.slice(0, 40))
  })
})
