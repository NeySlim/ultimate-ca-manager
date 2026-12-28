/** The state of the backups in a sentence, its tone in a word and an icon too, and what can be done from it. */
import { describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, opts) => (opts ? `${key} ${JSON.stringify(opts)}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

import BackupStatus from '../BackupStatus'

const show = (schedule, props = {}) => {
  const p = { schedule, limits: {}, canCreate: true, canRestore: true, running: false, onCreate: vi.fn(), onRestoreFile: vi.fn(), ...props }
  render(<BackupStatus {...p} />)
  return p
}
const state = () => document.querySelector('.backup-last')

describe('BackupStatus', () => {
  it('says plainly that nothing was ever backed up, with both ways out', () => {
    const p = show({ enabled: false, stored_count: 0, last_archive_age_seconds: null })
    expect(state()).toHaveTextContent('settings.backupNever')
    expect(state()).toHaveClass('bad')
    expect(state().querySelector('svg')).not.toBeNull()
    expect(screen.getByText('settings.backupNotPlanned')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /settings\.createBackup/ }))
    expect(p.onCreate).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: /settings\.restoreFromFile/ })).toBeEnabled()
  })

  it('says how old the last archive is and what comes next', () => {
    show({ enabled: true, frequency: 'weekly', retention_days: 30, stored_count: 3, last_archive_age_seconds: 7200, password_set: true })
    expect(state()).toHaveTextContent('settings.backupLast')
    expect(state()).not.toHaveClass('good')
    expect(screen.getByText(/settings\.backupPlanned .*"count":30/)).toBeInTheDocument()
  })

  it('says that the archives share the fate of the server, unless the cluster keeps them', () => {
    const stored = { enabled: true, frequency: 'daily', stored_count: 1, last_archive_age_seconds: 60, password_set: true }
    show(stored)
    expect(screen.getByTestId('backup-local')).toHaveTextContent('settings.backupLocalNote')
    cleanup()
    show(stored, { shared: true })
    expect(screen.queryByTestId('backup-local')).toBeNull()
    cleanup()
    show({ enabled: false, stored_count: 0 })
    expect(screen.queryByTestId('backup-local')).toBeNull()
  })

  it('does not call dated archives it cannot vouch for a backup', () => {
    show({ enabled: false, stored_count: 2, last_archive_age_seconds: null })
    expect(state()).toHaveTextContent('settings.backupNoneProven')
    expect(state()).toHaveClass('warn')
  })

  it('claims nothing before the schedule is read', () => {
    show({})
    expect(state()).toBeNull()
    expect(screen.queryByText('settings.backupNotPlanned')).toBeNull()
  })

  it('says why the last scheduled backup failed', () => {
    show({ enabled: true, stored_count: 1, last_archive_age_seconds: 9e5, password_set: true, last_outcome: 'failed', last_outcome_reason: 'disk full' })
    expect(screen.getByText(/settings\.backupLastFailed .*disk full/)).toBeInTheDocument()
  })

  it('offers no action the account may not take', () => {
    show({ stored_count: 0 }, { canCreate: false, canRestore: false })
    expect(screen.queryByRole('button')).toBeNull()
  })
})
