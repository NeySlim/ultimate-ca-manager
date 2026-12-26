import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, opts) => (opts ? `${key} ${JSON.stringify(opts)}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }), useMobile: () => ({ isMobile: false }) }))

import BackupSection from '../BackupSection'

const MiB = 1024 * 1024
const ARCHIVE = { filename: 'a.ucmbkp', size_bytes: 2 * MiB, created_at: '2026-11-20 10:05:00 UTC' }

const renderSection = ({ settings = {}, backupMeta = {}, backupSchedule, backups = [], updateSetting = vi.fn() } = {}) => render(
  <BackupSection
    settings={settings}
    updateSetting={updateSetting}
    hasPermission={() => true}
    backups={backups}
    backupMeta={backupMeta}
    backupSchedule={backupSchedule}
  />
)

describe('BackupSection size ceiling', () => {
  it('shows the ceiling and writes the stored size in the reader units', () => {
    const updateSetting = vi.fn()
    renderSection({ settings: { backup_max_total_mb: 512 }, updateSetting })
    const field = screen.getByLabelText('settings.backupMaxTotalMb')
    expect(field.value).toBe('512')
    fireEvent.change(field, { target: { value: '64' } })
    expect(updateSetting).toHaveBeenCalledWith('backup_max_total_mb', 64)
    // Emptied, it stays empty: the checks refuse it at the save, no 0 under the fingers
    fireEvent.change(field, { target: { value: '' } })
    expect(updateSetting).toHaveBeenLastCalledWith('backup_max_total_mb', '')
  })

  it('names the archive files retention neither counts nor removes', () => {
    renderSection({ backupSchedule: { stored_bytes: 0, stored_count: 0, uncounted_count: 2 } })
    expect(screen.getByTestId('backup-uncounted').textContent).toContain('"count":2')
  })

  it('says nothing of other files when there are none', () => {
    renderSection({ backupSchedule: { stored_bytes: 0, stored_count: 0, uncounted_count: 0 } })
    expect(screen.queryByTestId('backup-uncounted')).toBeNull()
  })

  it('warns when the server says the archives are above the saved ceiling', () => {
    renderSection({
      settings: { backup_max_total_mb: 1 }, backups: [ARCHIVE],
      backupSchedule: { stored_bytes: 2 * MiB, stored_count: 1, max_total_mb: 1, over_ceiling: true },
    })
    const alert = screen.getByText(/settings\.backupOverCeiling /).textContent
    expect(alert).toContain('"ceiling":1')
  })

  it('does not warn from the value being typed', () => {
    // Field at 1 MiB, archives at 2 MiB, but the saved ceiling is 4: nothing is over yet
    renderSection({
      settings: { backup_max_total_mb: 1 }, backups: [ARCHIVE],
      backupMeta: { total_size_all: '2.0 MB', total_all: 1, total_size_all_bytes: 2 * MiB },
      backupSchedule: { stored_bytes: 2 * MiB, stored_count: 1, max_total_mb: 4, over_ceiling: false },
    })
    expect(screen.queryByText(/settings\.backupOverCeiling/)).toBeNull()
  })

  it('does not warn before the server has answered', () => {
    renderSection({
      settings: { backup_max_total_mb: 1 }, backups: [ARCHIVE],
      backupMeta: { total_size_all: '2.0 MB', total_all: 1, total_size_all_bytes: 2 * MiB },
    })
    expect(screen.queryByText(/settings\.backupOverCeiling/)).toBeNull()
  })
})
