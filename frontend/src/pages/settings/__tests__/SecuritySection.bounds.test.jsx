/** A bounded field of Security is typed as the mockup's numbers and shows the error the save found on it. */
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'fr' } }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

import SecuritySection from '../SecuritySection'
import { encryptionProp } from './encryptionProp'

describe('SecuritySection bounded fields', () => {
  it('types the inactivity field as a number and marks it out of range', () => {
    render(
      <SecuritySection settings={{ session_timeout: 99999 * 60 }} updateSetting={vi.fn()} encryption={encryptionProp()} anomalies={[]} mtlsSettings={{}} cas={[]}
        hasPermission={() => true} fieldErrors={{ session_timeout: 'Durée hors plage : un entier de 5 à 1440 minutes.' }} />,
    )
    const field = screen.getByRole('textbox', { name: /settings\.sessionTimeout/ })
    expect(field).toHaveAttribute('inputmode', 'numeric')
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('Durée hors plage : un entier de 5 à 1440 minutes.')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: /settings\.maxLoginAttempts/ })).not.toHaveAttribute('aria-invalid')
  })
})
