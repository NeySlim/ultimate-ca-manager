import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }), useMobile: () => ({ isMobile: false }) }))

import BackupSection from '../BackupSection'
import { apiContract } from '../../../test/apiContract'

const renderSection = (settings, hasPermission = () => true) => {
  const updateSetting = vi.fn()
  render(
    <BackupSection
      settings={{ ...apiContract('settings_defaults').general, auto_backup_enabled: true, ...settings }}
      updateSetting={updateSetting}
      hasPermission={hasPermission}
      backups={[]}
    />
  )
  return updateSetting
}

describe('BackupSection scheduled-backup KDF', () => {
  it('shows automatic by default and stores the chosen KDF', () => {
    const updateSetting = renderSection({})
    const select = screen.getByLabelText('settings.backupKdf')
    expect(select.value).toBe('auto')
    fireEvent.change(select, { target: { value: 'pbkdf2' } })
    expect(updateSetting).toHaveBeenCalledWith('backup_kdf', 'pbkdf2')
  })

  it('shows the stored KDF', () => {
    renderSection({ backup_kdf: 'argon2id' })
    expect(screen.getByLabelText('settings.backupKdf').value).toBe('argon2id')
  })
})
