/**
 * The data and system sections on the mockup's settings gabarit: the backup frequency carries
 * the off switch, the restore file is checked before its dialog opens, the archives sort by
 * their headers, the database test and its confirmations, the appearance choices, the automatic
 * updates, and which tests the write guard holds.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, within, waitFor, act } from '@testing-library/react'

const mocks = vi.hoisted(() => ({
  getStatus: vi.fn(), testConnection: vi.fn(), migrateData: vi.fn(), switchBackend: vi.fn(), getProfile: vi.fn(),
  notify: { showError: vi.fn(), showSuccess: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn() },
  theme: { themeFamily: 'atelier', setThemeFamily: vi.fn(), mode: 'dark', setMode: vi.fn(), ownFamily: 'atelier', followInstance: vi.fn(),
    themes: [{ id: 'atelier', nameKey: 'themes.atelier', accent: 'var(--accent)' }, { id: 'aurore', nameKey: 'themes.aurore', accent: 'var(--accent)' }],
    themeFamilies: {
      atelier: { id: 'atelier', nameKey: 'themes.atelier', swatch: { dark: { surface: 'var(--raised)', accent: 'var(--accent)' }, light: { surface: 'var(--raised)', accent: 'var(--accent)' } } },
      aurore: { id: 'aurore', nameKey: 'themes.aurore', swatch: { dark: { surface: 'var(--raised)', accent: 'var(--accent)' }, light: { surface: 'var(--raised)', accent: 'var(--accent)' } } },
    },
    instanceTheme: { family: 'atelier', mode: 'system' }, setInstanceTheme: vi.fn() },
  getSettings: vi.fn(), updateBulk: vi.fn(),
  mobile: { forceDesktop: false, setForceDesktop: vi.fn(), screenWidth: 1600, breakpoints: { lg: 1024 }, isMobile: false },
  chooseLanguage: vi.fn(),
  get: vi.fn(), patch: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'fr' } }),
}))
vi.mock('../../../services', () => ({
  databaseService: { getStatus: mocks.getStatus, testConnection: mocks.testConnection, migrateData: mocks.migrateData, switchBackend: mocks.switchBackend },
  accountService: { getProfile: mocks.getProfile },
  apiClient: { get: mocks.get, patch: mocks.patch },
  settingsService: { getAll: mocks.getSettings, updateBulk: mocks.updateBulk },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => mocks.notify, useMobile: () => mocks.mobile }))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => mocks.mobile }))
vi.mock('../../../contexts/ThemeContext', () => ({ useTheme: () => mocks.theme }))
vi.mock('../../../lib/chooseLanguage', () => ({ chooseLanguage: mocks.chooseLanguage }))
vi.mock('../../../i18n', () => ({ languages: [{ code: 'en', name: 'English' }, { code: 'fr', name: 'Français' }] }))
vi.mock('../../../hooks/useSaveParts', async (original) => ({ ...await original(), useSavePart: () => {} }))

import BackupSection from '../BackupSection'
import DatabaseBackendSection from '../DatabaseBackendSection'
import AppearanceSettings from '../AppearanceSettings'
import AutoUpdateSettings from '../AutoUpdateSettings'
import FipsPreflightPanel from '../FipsPreflightPanel'
import AuditSection from '../AuditSection'
import { BackupDialog, RestoreDialog } from '../BackupDialogs'
import { openFolds } from './openFolds'
import { rowAction, rowMenu } from './rowActions'

const all = () => true
const backup = (props = {}) => {
  const p = {
    settings: { auto_backup_enabled: true, backup_frequency: 'weekly' }, updateSetting: vi.fn(), hasPermission: all,
    backups: [], backupMeta: {}, updateBackupQuery: vi.fn(), onRestoreFile: vi.fn(), onCreate: vi.fn(),
    toggleSelectBackup: vi.fn(), toggleSelectAllBackups: vi.fn(), clearBackupSelection: vi.fn(), handleBulkDeleteBackups: vi.fn(),
    handleDownloadBackup: vi.fn(), handleDeleteBackup: vi.fn(), ...props,
  }
  render(<BackupSection {...p} />)
  return p
}
const archives = [
  { filename: 'a.ucmbkp', size_bytes: 1024, created_at: '2026-11-20 10:05:00 UTC' },
  { filename: 'b.ucmbkp', size_bytes: 2048, created_at: '2026-11-19 10:05:00 UTC' },
]

beforeEach(() => {
  vi.clearAllMocks()
  mocks.mobile.isMobile = false
})

describe('Backup: the mockup frequency', () => {
  it('shows a disabled schedule as « off » and switches it on with the cadence chosen', () => {
    const p = backup({ settings: { auto_backup_enabled: false, backup_frequency: 'monthly' } })
    const freq = screen.getByLabelText('settings.backupFrequency')
    expect(freq.value).toBe('off')
    expect([...freq.options].map((o) => o.value)).toEqual(['daily', 'weekly', 'monthly', 'off'])
    // The fields of a scheduled archive only while it runs
    expect(screen.queryByLabelText(/settings.autoBackupPassword/)).toBeNull()
    fireEvent.change(freq, { target: { value: 'daily' } })
    expect(p.updateSetting).toHaveBeenCalledWith('auto_backup_enabled', true)
    expect(p.updateSetting).toHaveBeenCalledWith('backup_frequency', 'daily')
  })

  it('« off » stops the schedule and keeps the cadence', () => {
    const p = backup()
    const freq = screen.getByLabelText('settings.backupFrequency')
    expect(freq.value).toBe('weekly')
    fireEvent.change(freq, { target: { value: 'off' } })
    expect(p.updateSetting).toHaveBeenCalledWith('auto_backup_enabled', false)
    expect(p.updateSetting).not.toHaveBeenCalledWith('backup_frequency', 'off')
  })
})

describe('Backup: the restore file', () => {
  it('refuses a file above the announced ceiling under the field, without opening the dialog', async () => {
    const p = backup({ backupMeta: { restore_limits: { archive_bytes: 10, upload_bytes: 10 } } })
    const input = document.getElementById('set-restore_file')
    await act(async () => { fireEvent.change(input, { target: { files: [new File(['x'.repeat(20)], 'big.ucmbkp')] } }) })
    expect(p.onRestoreFile).not.toHaveBeenCalled()
    const pick = screen.getByRole('button', { name: /settings.restoreFromFile/ })
    expect(pick).toHaveAccessibleDescription('settings.restoreTooLarge')
    expect(document.getElementById('err-set-restore_file')).toHaveTextContent('settings.restoreTooLarge')
  })

  it('opens the restore dialog with a file it accepts', async () => {
    const p = backup({ backupMeta: { restore_limits: { archive_bytes: 100, upload_bytes: 100 } } })
    const file = new File(['abc'], 'ok.ucmbkp')
    // The button opens the hidden file input
    const input = document.getElementById('set-restore_file')
    const click = vi.spyOn(input, 'click')
    fireEvent.click(screen.getByRole('button', { name: /settings.restoreFromFile/ }))
    expect(click).toHaveBeenCalled()
    await act(async () => { fireEvent.change(input, { target: { files: [file] } }) })
    expect(p.onRestoreFile).toHaveBeenCalledWith(file)
  })
})

describe('Backup: the archives in the module table', () => {
  it('sorts by its headers alone, the server order kept in the query: a new column ascending, the sorted one reversed', () => {
    const p = backup({ backups: archives, backupQuery: { sort: 'created_desc' } })
    expect(screen.getByRole('columnheader', { name: /table.fullCreated/ })).toHaveAttribute('aria-sort', 'descending')
    fireEvent.click(screen.getByRole('button', { name: /table.fullCreated/ }))
    expect(p.updateBackupQuery).toHaveBeenLastCalledWith({ sort: 'created_asc' })
    fireEvent.click(screen.getByRole('button', { name: /settings.backupSize/ }))
    expect(p.updateBackupQuery).toHaveBeenLastCalledWith({ sort: 'size_asc' })
    // One sort control for one list: no select beside the headers
    expect(document.querySelector('#backup-sort')).toBeNull()
    // The size is a number, at the right; the archive names its row, its whole name in a title
    expect(screen.getByRole('columnheader', { name: /settings.backupSize/ })).toHaveClass('num')
    expect(screen.getByText('a.ucmbkp')).toHaveAttribute('title', 'a.ucmbkp')
  })

  it('selects for the bulk delete and clears the selection from its bar', () => {
    const p = backup({ backups: archives, selectedBackups: ['a.ucmbkp'] })
    fireEvent.click(screen.getByLabelText(/table.selectRow/, { selector: '[data-select="b.ucmbkp"]' }))
    expect(p.toggleSelectBackup).toHaveBeenCalledWith('b.ucmbkp')
    const bar = screen.getByRole('group', { name: 'table.selection' })
    fireEvent.click(within(bar).getByRole('button', { name: /settings.backupDeleteSelected/ }))
    expect(p.handleBulkDeleteBackups).toHaveBeenCalled()
    fireEvent.click(within(bar).getByRole('button', { name: 'table.clearSelection' }))
    expect(p.clearBackupSelection).toHaveBeenCalled()
  })

  it('keeps the selection and the delete from a reader without admin:system', () => {
    backup({ backups: archives, hasPermission: (perm) => perm !== 'admin:system' })
    expect(document.querySelector('[data-select]')).toBeNull()
    for (const name of ['a.ucmbkp', 'b.ucmbkp']) {
      const row = screen.getByText(name).closest('tr')
      expect(rowMenu(row, 'common.delete')).toBeNull()
      expect(rowAction(row, 'common.download')).not.toBeNull()
    }
  })

  it('keeps download and delete on each card of a phone', () => {
    mocks.mobile.isMobile = true
    const p = backup({ backups: archives })
    const name = screen.getByText('a.ucmbkp')
    // The name wraps after its separators, never inside its extension
    expect(name.querySelector('wbr')).not.toBeNull()
    const card = name.closest('.mobile-record')
    // Its date and its size named by their columns
    expect([...card.querySelectorAll('.row-meta .fact-label')].map((l) => l.textContent)).toEqual(['table.fullCreated', 'settings.backupSize'])
    fireEvent.click(rowAction(card, 'common.download'))
    expect(p.handleDownloadBackup).toHaveBeenCalledWith('a.ucmbkp')
    fireEvent.click(rowMenu(card, 'common.delete'))
    expect(p.handleDeleteBackup).toHaveBeenCalledWith('a.ucmbkp')
  })
})

describe('Database: change of backend', () => {
  beforeEach(() => {
    mocks.getStatus.mockResolvedValue({ data: { backend: 'sqlite', version: '3.45', table_count: 80, size_bytes: 1024, uri_redacted: 'sqlite:///x.db', healthy: true, is_docker: false } })
    mocks.getProfile.mockResolvedValue({ data: { has_local_password: true, two_factor_enabled: false } })
    mocks.testConnection.mockResolvedValue({ data: { success: true, message: 'ok' } })
  })

  const openConfirm = async (action) => {
    render(<DatabaseBackendSection />)
    const url = await screen.findByLabelText('settings.backend.targetUrl')
    openFolds()
    fireEvent.change(url, { target: { value: 'postgresql://u:p@db:5432/ucm' } })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /settings.backend.test/ })) })
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`settings.backend.${action}`) }))
    return screen.findByRole('dialog')
  }

  it('tests the typed URL, then opens the migration confirmation in the mockup dialog', async () => {
    mocks.testConnection.mockResolvedValue({ data: { success: true, message: 'PostgreSQL 16 reachable' } })
    render(<DatabaseBackendSection />)
    const url = await screen.findByLabelText('settings.backend.targetUrl')
    openFolds()
    const migrate = screen.getByRole('button', { name: /settings.backend.migrateData/ })
    expect(migrate).toBeDisabled()
    expect(screen.getByRole('button', { name: /settings.backend.test/ })).toBeDisabled()
    fireEvent.change(url, { target: { value: 'postgresql://u:p@db:5432/ucm' } })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /settings.backend.test/ })) })
    expect(mocks.testConnection).toHaveBeenCalledWith('postgresql://u:p@db:5432/ucm')
    expect(screen.getByRole('status')).toHaveTextContent('PostgreSQL 16 reachable')
    expect(screen.getByRole('status')).toHaveClass('good')
    fireEvent.click(migrate)
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('settings.backend.confirmMigrateMessage')).toBeInTheDocument()
    expect(dialog.querySelector('.modal-actions')).not.toBeNull()
  })

  it('shows a failed test as the server says it and keeps switch and migration closed', async () => {
    mocks.testConnection.mockRejectedValue(Object.assign(new Error('connection refused'), {
      status: 400, data: { type: 'urn:ucm:problem:connection-test-failed', details: { reason: 'unreachable' },
        data: { success: false, message: 'connection refused' } },
    }))
    render(<DatabaseBackendSection />)
    const url = await screen.findByLabelText('settings.backend.targetUrl')
    openFolds()
    fireEvent.change(url, { target: { value: 'postgresql://u:p@db:5432/ucm' } })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /settings.backend.test/ })) })
    expect(screen.getByRole('status')).toHaveTextContent('connection refused')
    expect(screen.getByRole('status')).toHaveClass('bad')
    expect(screen.getByRole('button', { name: /settings.backend.migrateData/ })).toBeDisabled()
  })

  it('says what the migration verified in the interface language', async () => {
    mocks.migrateData.mockResolvedValue({ message: 'Migrated', data: { stats: { tables_migrated: 12, rows_migrated: 3400 } } })
    const dialog = await openConfirm('migrateData')
    fireEvent.change(within(dialog).getByLabelText('settings.backend.confirmPassword'), { target: { value: 'pw' } })
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'settings.backend.confirmMigrateButton' })) })
    expect(mocks.notify.showSuccess).toHaveBeenCalledWith('Migrated (settings.backend.migrationVerified)')
  })

  it.each([
    ['migrateData', 'confirmMigrateButton', 'migrateData'],
    ['switchOnly', 'confirmSwitchButton', 'switchBackend'],
  ])('asks the password again before %s and sends it', async (action, button, call) => {
    mocks[call].mockResolvedValue({ message: 'ok', data: {} })
    const dialog = await openConfirm(action)
    const password = within(dialog).getByLabelText('settings.backend.confirmPassword')
    expect(password).toHaveAttribute('type', 'password')
    const confirm = within(dialog).getByRole('button', { name: `settings.backend.${button}` })
    expect(confirm).toBeDisabled()
    fireEvent.change(password, { target: { value: 'secret pw' } })
    await act(async () => { fireEvent.click(confirm) })
    expect(mocks[call]).toHaveBeenCalledWith('postgresql://u:p@db:5432/ucm', { password: 'secret pw' })
  })

  it('asks an account without a password for its authenticator code', async () => {
    mocks.getProfile.mockResolvedValue({ data: { has_local_password: false, two_factor_enabled: true } })
    mocks.switchBackend.mockResolvedValue({ message: 'ok', data: {} })
    const dialog = await openConfirm('switchOnly')
    expect(within(dialog).queryByLabelText('settings.backend.confirmPassword')).toBeNull()
    fireEvent.change(within(dialog).getByLabelText('settings.backend.confirmCode'), { target: { value: '123456' } })
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'settings.backend.confirmSwitchButton' })) })
    expect(mocks.switchBackend).toHaveBeenCalledWith('postgresql://u:p@db:5432/ucm', { code: '123456' })
  })

  it('tells an account with neither what to do, and sends nothing', async () => {
    mocks.getProfile.mockResolvedValue({ data: { has_local_password: false, two_factor_enabled: false } })
    const dialog = await openConfirm('migrateData')
    expect(within(dialog).getByRole('alert')).toHaveTextContent('settings.backend.confirmNoProof')
    expect(within(dialog).getByRole('button', { name: 'settings.backend.confirmMigrateButton' })).toBeDisabled()
    expect(mocks.migrateData).not.toHaveBeenCalled()
  })

  it('follows the proof the server asks for', async () => {
    mocks.migrateData.mockRejectedValue(Object.assign(new Error('no proof'), { status: 403, data: { details: { reauth: 'none' } } }))
    const dialog = await openConfirm('migrateData')
    fireEvent.change(within(dialog).getByLabelText('settings.backend.confirmPassword'), { target: { value: 'pw' } })
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'settings.backend.confirmMigrateButton' })) })
    expect(mocks.notify.showError).toHaveBeenCalledWith('no proof')
    expect(within(screen.getByRole('dialog')).getByRole('alert')).toHaveTextContent('settings.backend.confirmNoProof')
  })

  it('names its health in words and offers the redacted URI to copy', async () => {
    render(<DatabaseBackendSection />)
    expect((await screen.findByText('settings.backend.healthy')).closest('.badge')).toHaveClass('good')
    expect(screen.getByText('sqlite:///x.db').closest('.code-value')).toHaveClass('url')
    expect(screen.getByRole('button', { name: /^protocols\.copyValue/ })).toBeInTheDocument()
  })
})

describe('Appearance', () => {
  it('picks the theme, the mode and the language', () => {
    render(<AppearanceSettings />)
    const family = screen.getByRole('group', { name: 'settings.colorTheme' })
    expect(within(family).getByRole('button', { name: 'themes.atelier' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(within(family).getByRole('button', { name: 'themes.aurore' }))
    expect(mocks.theme.setThemeFamily).toHaveBeenCalledWith('aurore')
    fireEvent.click(within(screen.getByRole('group', { name: 'settings.appearanceMode' })).getByRole('button', { name: 'settings.light' }))
    expect(mocks.theme.setMode).toHaveBeenCalledWith('light')
    fireEvent.change(screen.getByLabelText('settings.interfaceLanguage'), { target: { value: 'en' } })
    expect(mocks.chooseLanguage).toHaveBeenCalledWith(expect.anything(), 'en')
    fireEvent.click(screen.getByRole('checkbox', { name: 'settings.forceDesktopLayout' }))
    expect(mocks.mobile.setForceDesktop).toHaveBeenCalledWith(true)
  })
})

describe('Appearance: the instance theme (#485)', () => {
  beforeEach(() => {
    mocks.theme.instanceTheme = { family: 'atelier', mode: 'system' }
    mocks.theme.ownFamily = 'atelier'
    mocks.getSettings.mockResolvedValue({ data: { instance_theme_family: 'atelier', instance_theme_mode: 'system' } })
    mocks.updateBulk.mockResolvedValue({ data: {} })
  })

  it('offers the instance default first among the own choices, pressed while no family is chosen', () => {
    mocks.theme.ownFamily = null
    render(<AppearanceSettings />)
    const family = screen.getByRole('group', { name: 'settings.colorTheme' })
    const buttons = within(family).getAllByRole('button')
    expect(buttons[0]).toHaveTextContent('shell.theme.instance')
    expect(buttons[0]).toHaveAttribute('aria-pressed', 'true')
    expect(within(family).getByRole('button', { name: 'themes.atelier' })).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(within(family).getByRole('button', { name: 'themes.aurore' }))
    expect(mocks.theme.setThemeFamily).toHaveBeenCalledWith('aurore')
  })

  it('the instance entry follows the default again', () => {
    render(<AppearanceSettings />)
    fireEvent.click(within(screen.getByRole('group', { name: 'settings.colorTheme' })).getByRole('button', { name: /shell\.theme\.instance/ }))
    expect(mocks.theme.followInstance).toHaveBeenCalledTimes(1)
  })

  it('says whom the default applies to, and hands family and mode to the page draft with write:settings', () => {
    const updateSetting = vi.fn()
    render(<AppearanceSettings canWrite={() => true} updateSetting={updateSetting}
      settings={{ instance_theme_family: 'aurore', instance_theme_mode: 'dark' }} />)
    const group = screen.getByTestId('instance-theme')
    expect(within(group).getByText('settings.instanceTheme.hint')).toBeInTheDocument()
    expect(within(group).queryByRole('button', { name: 'settings.instanceTheme.save' })).toBeNull()
    expect(within(group).getByLabelText('settings.instanceTheme.family')).toHaveValue('aurore')
    expect(within(group).getByRole('img')).toHaveAttribute('data-theme-preview', 'aurore')
    fireEvent.change(within(group).getByLabelText('settings.instanceTheme.family'), { target: { value: 'atelier' } })
    fireEvent.click(within(within(group).getByRole('group', { name: 'settings.instanceTheme.mode' })).getByRole('button', { name: 'shell.theme.light' }))
    expect(updateSetting.mock.calls).toEqual([['instance_theme_family', 'atelier'], ['instance_theme_mode', 'light']])
    // Nothing applied nor stored by the section itself
    expect(mocks.updateBulk).not.toHaveBeenCalled()
    expect(mocks.theme.setInstanceTheme).not.toHaveBeenCalled()
  })

  it('without write:settings the default is shown, not changed', () => {
    render(<AppearanceSettings canWrite={() => false} updateSetting={vi.fn()}
      settings={{ instance_theme_family: 'aurore', instance_theme_mode: 'dark' }} />)
    const group = screen.getByTestId('instance-theme')
    expect(within(group).getByLabelText('settings.instanceTheme.family')).toBeDisabled()
  })

  it('without read:settings the public default of the theme is shown, read-only', () => {
    mocks.theme.instanceTheme = { family: 'aurore', mode: 'light' }
    render(<AppearanceSettings canWrite={() => true} updateSetting={vi.fn()} settings={{}} />)
    const group = screen.getByTestId('instance-theme')
    expect(within(group).getByLabelText('settings.instanceTheme.family')).toHaveValue('aurore')
    expect(within(group).getByLabelText('settings.instanceTheme.family')).toBeDisabled()
  })
})

describe('Automatic updates', () => {
  it('asks the hour only while the installation is automatic', async () => {
    mocks.get.mockResolvedValue({ data: { channel: 'stable', auto_install: false, hour: 4, popup_enabled: true, can_auto_update: true } })
    render(<AutoUpdateSettings />)
    const auto = await screen.findByRole('checkbox', { name: 'settings.autoUpdateEnable' })
    expect(screen.queryByLabelText('settings.autoUpdateHour')).toBeNull()
    fireEvent.click(auto)
    await waitFor(() => expect(screen.getByLabelText('settings.autoUpdateHour').value).toBe('4'))
  })

  it('cannot switch the installation on under Docker, and says why', async () => {
    mocks.get.mockResolvedValue({ data: { channel: 'rc', auto_install: false, hour: 3, popup_enabled: false, can_auto_update: false } })
    render(<AutoUpdateSettings />)
    const auto = await screen.findByRole('checkbox', { name: 'settings.autoUpdateEnable' })
    expect(auto).toBeDisabled()
    expect(auto).toHaveAccessibleDescription('settings.autoUpdateDockerHint')
    expect(screen.getByLabelText('settings.autoUpdateChannel').value).toBe('rc')
  })
})

describe('Tests and the write guard', () => {
  it('lets a read-only check run (FIPS preflight), holds a test that sends (syslog)', () => {
    render(<FipsPreflightPanel />)
    expect(screen.getByRole('button', { name: /settings.fipsPreflight.run/ })).not.toHaveAttribute('data-write')
    render(<AuditSection settings={{}} updateSetting={vi.fn()} hasPermission={all} syslogConfig={{ enabled: true, categories: [] }}
      updateSyslogConfig={vi.fn()} handleTestSyslog={vi.fn()} />)
    expect(screen.getByRole('button', { name: /settings.syslogTest/ })).toHaveAttribute('data-write')
  })
})

describe('Backup and restore dialogs', () => {
  const create = (props) => {
    const p = { password: '', setPassword: vi.fn(), problem: null, loading: false, onClose: vi.fn(), onCreate: vi.fn(), onCancelJob: vi.fn(), onDownload: vi.fn(), ...props }
    render(<BackupDialog {...p} />)
    return p
  }

  it('creates on Enter once the password passes, never while it is refused', () => {
    const refused = create({ password: 'short', problem: 'settings.passwordMinLength' })
    const field = screen.getByLabelText('settings.encryptionPassword')
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('button', { name: /settings.createAndDownload/ })).toBeDisabled()
    fireEvent.submit(field.closest('form'))
    expect(refused.onCreate).not.toHaveBeenCalled()
  })

  it('creates from a password it accepts, the field focused at the opening', () => {
    const p = create({ password: 'a long enough passphrase' })
    const field = screen.getByLabelText('settings.encryptionPassword')
    expect(document.activeElement).toBe(field)
    fireEvent.change(screen.getByLabelText('settings.backupPasswordAgain'), { target: { value: 'a long enough passphrase' } })
    fireEvent.submit(field.closest('form'))
    expect(p.onCreate).toHaveBeenCalledOnce()
  })

  it('creates nothing while the password typed again differs, and says so once that field is left', () => {
    const p = create({ password: 'a long enough passphrase' })
    const again = screen.getByLabelText('settings.backupPasswordAgain')
    fireEvent.submit(again.closest('form'))
    fireEvent.change(again, { target: { value: 'a long enough' } })
    expect(screen.queryByText('settings.backupPasswordDiffers')).toBeNull()
    fireEvent.blur(again)
    expect(again).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('settings.backupPasswordDiffers')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /settings.createAndDownload/ })).toBeDisabled()
    fireEvent.submit(again.closest('form'))
    expect(p.onCreate).not.toHaveBeenCalled()
  })

  it('restores only with a password of 12 characters or more', () => {
    const p = { job: { running: false, signInNeeded: false }, file: new File(['x'], 'x.ucmbkp'), password: 'eleven char', setPassword: vi.fn(),
      onClose: vi.fn(), onCancel: vi.fn(), onRestore: vi.fn(), onCancelJob: vi.fn(), onSignIn: vi.fn() }
    const { rerender } = render(<RestoreDialog {...p} />)
    expect(screen.getByRole('button', { name: /settings.restoreBackup/ })).toBeDisabled()
    expect(screen.getByText('x.ucmbkp')).toBeInTheDocument()
    rerender(<RestoreDialog {...p} password="twelve chars" />)
    fireEvent.submit(screen.getByLabelText('settings.backupPassword').closest('form'))
    expect(p.onRestore).toHaveBeenCalledOnce()
  })
})
