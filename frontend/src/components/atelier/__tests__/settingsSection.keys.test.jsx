import { describe, it, expect, vi, afterEach } from 'vitest'
import { render } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k) => k, i18n: { language: 'en' } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

import { SettingsSection } from '../SettingsView'
import { soleLegendsOff } from '../../../pages/protocols/atelierParts'

afterEach(() => vi.restoreAllMocks())

describe('SettingsSection keys', () => {
  it('keys a lone group whose legend soleLegendsOff removed', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {})
    const [section] = soleLegendsOff([{ id: 's', label: 'Server', groups: [
      { legend: 'Server', fields: [{ key: 'url', label: 'URL', type: 'text' }] },
    ] }])
    expect(section.groups[0].legend).toBeUndefined()
    render(<SettingsSection section={section} values={{ url: '' }} errors={{}} onChange={() => {}} />)
    expect(error.mock.calls.map((c) => c.join(' ')).filter((m) => /unique "key"/.test(m))).toEqual([])
  })
})
