/** The settings search: a setting found by its name without its accents, the section that holds it said, its field opened. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'

const WORDS = {
  'settings.tabs.security': 'Sécurité', 'settings.tabs.email': 'E-mail', 'settings.tabs.autoRenewal': 'Renouvellement automatique',
  'settings.lockoutDuration': 'Durée du verrouillage', 'settings.smtpHost': 'Serveur SMTP',
}
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => WORDS[key] || key, i18n: { language: 'fr' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

import SettingsSearch from '../SettingsSearch'

const SECTIONS = [{ id: 'security', labelKey: 'settings.tabs.security' }, { id: 'email', labelKey: 'settings.tabs.email' }]
const at = { url: '' }
const Where = () => { const l = useLocation(); at.url = l.pathname + l.search + l.hash; return null }
const field = () => screen.getByRole('combobox', { name: 'settings.search.label' })
const look = (value) => fireEvent.change(field(), { target: { value } })
const found = () => screen.queryAllByRole('option').map((o) => o.textContent)

beforeEach(() => render(<MemoryRouter><SettingsSearch sections={SECTIONS} /><Where /></MemoryRouter>))

describe('SettingsSearch', () => {
  it('finds a setting by its name, accents and case aside, with its section, and opens its field on Enter', () => {
    look('DUREE verr')
    expect(found()).toEqual(['Durée du verrouillageSécurité'])
    fireEvent.keyDown(field(), { key: 'Enter' })
    expect(at.url).toBe('/settings?tab=security#set-lockout_duration')
    expect(field()).toHaveValue('')
    expect(found()).toEqual([])
  })

  it('finds a setting that moved to another page, and no field of a section the viewer does not have', () => {
    look('renouvellement')
    fireEvent.click(screen.getByRole('option', { name: 'Renouvellement automatique' }))
    expect(at.url).toBe('/deployment?tab=renewal')
    // Backup is not among the sections given
    look('backup retention')
    expect(found()).toEqual(['settings.search.none'])
  })

  it('is walked with the arrows, the current one said to the reader, and Escape empties it', () => {
    look('email')
    const active = () => document.getElementById(field().getAttribute('aria-activedescendant'))
    const first = active()
    expect(first).toHaveAttribute('aria-selected', 'true')
    fireEvent.keyDown(field(), { key: 'ArrowDown' })
    expect(active()).not.toBe(first)
    expect(active()).toHaveAttribute('aria-selected', 'true')
    fireEvent.keyDown(field(), { key: 'Escape' })
    expect(field()).toHaveValue('')
    expect(field()).toHaveAttribute('aria-expanded', 'false')
  })
})
