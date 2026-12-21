/**
 * Settings > Backup: the archive list shows the answer to its latest request; a slower earlier
 * one (a shorter search) never replaces the search typed meanwhile, nor reports its failure.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../settings/BackupSection', () => ({
  default: ({ backups, updateBackupQuery }) => (
    <>
      <ul>{backups.map((b) => <li key={b.filename}>{b.filename}</li>)}</ul>
      <button type="button" onClick={() => updateBackupQuery({ search: 'wa' })}>first</button>
      <button type="button" onClick={() => updateBackupQuery({ search: 'wanted' })}>second</button>
    </>
  ),
}))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true,
    isAdmin: () => true, permissions: ['*'],
  }),
}))
vi.mock('../../services/jobs.service', async (importOriginal) => {
  const real = await importOriginal()
  return { ...real, default: { get: vi.fn(), list: vi.fn(), cancel: vi.fn() } }
})
const reportSilentFailure = vi.hoisted(() => vi.fn())
vi.mock('../../lib/silentFailure', () => ({ reportSilentFailure }))

import './pageRenderingSetup.jsx'
import SettingsPage from '../SettingsPage'
import { systemService } from '../../services/system.service'
import jobsService from '../../services/jobs.service'

const page = (...names) => ({ data: { items: names.map((filename) => ({ filename })), meta: { total: names.length, pages: 1, page: 1 } } })

describe('SettingsPage: stale archive lists', () => {
  let calls
  beforeEach(() => {
    calls = []
    jobsService.list.mockResolvedValue({ data: [] })
    systemService.listBackups = vi.fn(() => new Promise((resolve, reject) => calls.push({ resolve, reject })))
  })
  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
  })

  // The section shows once its opening read ends; two searches follow, the first one slow
  const twoSearches = async () => {
    render(<MemoryRouter initialEntries={['/settings?tab=backup']}><SettingsPage /></MemoryRouter>)
    await waitFor(() => expect(calls).toHaveLength(1))
    await act(async () => calls[0].resolve(page()))
    await act(async () => (await screen.findByText('first')).click())
    await act(async () => screen.getByText('second').click())
    await waitFor(() => expect(calls).toHaveLength(3))
  }

  it('keeps the search results when an earlier search arrives after them', async () => {
    await twoSearches()
    await act(async () => calls[2].resolve(page('wanted.tar.gz')))
    await act(async () => calls[1].resolve(page('other.tar.gz')))
    expect(screen.getByText('wanted.tar.gz')).toBeInTheDocument()
    expect(screen.queryByText('other.tar.gz')).not.toBeInTheDocument()
  })

  it('reports no failure of an earlier request that fails after the latest', async () => {
    await twoSearches()
    await act(async () => calls[2].resolve(page('wanted.tar.gz')))
    await act(async () => calls[1].reject(new Error('slow and failed')))
    expect(reportSilentFailure).not.toHaveBeenCalledWith('loadBackups', expect.anything())
    expect(screen.getByText('wanted.tar.gz')).toBeInTheDocument()
  })
})
