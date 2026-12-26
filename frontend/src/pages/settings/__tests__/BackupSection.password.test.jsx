import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }), useMobile: () => ({ isMobile: false }) }))

import BackupSection from '../BackupSection'

const renderSection = (settings, extra = {}) => render(
  <BackupSection
    settings={{ auto_backup_enabled: true, backup_password: '', ...settings }}
    updateSetting={vi.fn()}
    hasPermission={() => true}
    backups={[]}
    {...extra}
  />
)

describe('BackupSection scheduled-backup password status', () => {
  it('says a password is set and offers to clear it, without showing it', () => {
    const handleClearBackupPassword = vi.fn()
    renderSection({ backup_password_set: true }, { handleClearBackupPassword })

    expect(screen.getByText('settings.backupPasswordSet')).toBeInTheDocument()
    expect(screen.getByText('settings.backupPasswordKeepHelper')).toBeInTheDocument()
    fireEvent.click(screen.getByText('settings.clearBackupPassword'))
    expect(handleClearBackupPassword).toHaveBeenCalledOnce()
  })

  it('says none is set and offers nothing to clear', () => {
    renderSection({ backup_password_set: false }, { handleClearBackupPassword: vi.fn() })

    expect(screen.getByText('settings.backupPasswordNotSet')).toBeInTheDocument()
    expect(screen.queryByText('settings.clearBackupPassword')).not.toBeInTheDocument()
  })
})

describe('BackupSection: schedule stored on without a password', () => {
  it('says nothing is backed up, under the state', () => {
    renderSection({ backup_password_set: false }, { backupSchedule: { enabled: true, password_set: false, stored_count: 0 } })
    expect(screen.getByText('settings.backupScheduleNoPassword')).toBeInTheDocument()
  })

  it('says nothing once the stored state has a password', () => {
    renderSection({ backup_password_set: true }, { backupSchedule: { enabled: true, password_set: true, stored_count: 0 } })
    expect(screen.queryByText('settings.backupScheduleNoPassword')).not.toBeInTheDocument()
  })

  it('marks the password field the save check refused', () => {
    renderSection({ backup_password_set: false }, { fieldErrors: { backup_password: 'needs a password' } })
    expect(screen.getByText('needs a password')).toBeInTheDocument()
    expect(document.getElementById('set-backup_password')).toHaveAttribute('aria-invalid', 'true')
  })
})
