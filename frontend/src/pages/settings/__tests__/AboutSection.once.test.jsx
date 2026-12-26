/**
 * The version and the live state of the service (start, memory, Python, environment) are told once:
 * by the update check above and by the service status of General, not again in About.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }) }))
vi.mock('../../../services', () => ({ systemService: {} }))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showError: vi.fn(), showSuccess: vi.fn() }) }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ isAdmin: () => false, hasPermission: () => false }) }))
vi.mock('../FipsPreflightPanel', () => ({ default: () => null }))
vi.mock('../CompliancePreflightPanel', () => ({ default: () => null }))

import AboutSection from '../AboutSection'

describe('About', () => {
  it('leaves the version to the update check and the service state to General', () => {
    render(<AboutSection />)
    expect(screen.getByText('GNU AGPL v3.0 only')).toBeInTheDocument()
    expect(screen.queryByText('3.0')).toBeNull()
    for (const term of ['settings.about.pythonVersion', 'settings.about.started', 'settings.about.memory', 'settings.about.environment']) {
      expect(screen.queryByText(term)).toBeNull()
    }
  })
})
