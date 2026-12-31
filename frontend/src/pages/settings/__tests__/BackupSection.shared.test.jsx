import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

const copy = vi.fn(async () => true)
vi.mock('../../../hooks/useClipboard', () => ({
  useClipboard: () => ({ copy, isCopied: () => false }),
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }), useMobile: () => ({ isMobile: false }) }))

import BackupSection from '../BackupSection'
import { rowMenu } from './rowActions'

const archive = { filename: 'ucm_backup_1.ucmbkp', size: '1.0 MB', created_at: '2026-11-14 10:00:00 UTC' }

const renderSection = (backupMeta, backups) => render(
  <BackupSection
    settings={{}}
    updateSetting={vi.fn()}
    hasPermission={() => true}
    backups={backups}
    backupMeta={backupMeta}
  />
)

describe('BackupSection, the disk', () => {
  it('gives beside the free space the free share, not the used one', () => {
    const { container } = renderSection({ total: 1, disk_free_bytes: 1024 ** 3, disk_used_pct: 78 }, [archive])
    expect(container.querySelector('.backup-summary').textContent).toMatch(/\(22\s?%\)/)
  })
})

describe('BackupSection in high availability', () => {
  it('names the node of each archive and says the database is not a recovery of itself', () => {
    renderSection({ storage: 'database', total: 1 }, [{ ...archive, node: 'node-a', sha256: 'ab'.repeat(32) }])
    expect(screen.getByText('settings.backupSharedStoreNote')).toBeTruthy()
    expect(screen.getByText(/node-a/)).toBeTruthy()
  })

  it('copies the whole SHA-256 of an archive from its menu, offered only when the server gives one', () => {
    const sha256 = '0123456789ab' + 'cd'.repeat(26)
    renderSection({ storage: 'database', total: 2 }, [{ ...archive, node: 'node-a', sha256 }, { ...archive, filename: 'other.ucmbkp' }])
    const row = (name) => screen.getByText(name).closest('tr')
    expect(rowMenu(row('other.ucmbkp'), 'settings.backupCopySha256')).toBeNull()
    fireEvent.click(rowMenu(row(archive.filename), 'settings.backupCopySha256'))
    expect(copy).toHaveBeenCalledWith(sha256)
  })

  it('says nothing of nodes for archives on disk', () => {
    renderSection({ storage: 'disk', total: 1 }, [archive])
    expect(screen.queryByText('settings.backupSharedStoreNote')).toBeNull()
    expect(screen.queryByText(/settings.backupNode/)).toBeNull()
  })
})
