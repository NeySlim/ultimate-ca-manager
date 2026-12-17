/**
 * A failed Smart Import is rolled back: never announced as complete, even with counts (#504).
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
  Trans: ({ children }) => children,
}))

const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn() }))
vi.mock('../../contexts/NotificationContext', () => ({ useNotification: () => notify }))

const post = vi.hoisted(() => vi.fn())
vi.mock('../../services', () => ({ apiClient: { post } }))

import { ImportResultStep, SmartImportWidget } from '../SmartImport'

const FAILED = { success: false, cas_imported: 1, cas_completed: 1, errors: ['refused'], warnings: [],
                 warning_details: [{ code: 'cross_certificate_attached' }],
                 imported_ids: { cas: [3], completed_cas: [4], certificates: [], csrs: [] } }

describe('failed smart import', () => {
  it('result step says nothing was imported and shows the error', () => {
    render(<ImportResultStep importResult={FAILED} onReset={() => {}} onDone={() => {}} />)
    expect(screen.queryByText('import.importComplete')).toBeNull()
    expect(screen.getByText('import.noObjectsImported')).toBeInTheDocument()
    expect(screen.getAllByText('refused').length).toBeGreaterThan(0)
  })

  it('widget shows no success toast', async () => {
    post.mockImplementation(async (url) => (url === '/import/analyze'
      ? { data: { objects: [{ type: 'certificate', index: 0, subject: 'CN=a', is_ca: true }], chains: [],
                  matching: {}, validation: {} } }
      : { data: FAILED }))
    render(<SmartImportWidget />)
    fireEvent.change(screen.getByPlaceholderText('import.pastePemPlaceholder'),
      { target: { value: '-----BEGIN CERTIFICATE-----' } })
    fireEvent.click(screen.getByRole('button', { name: 'import.analyze' }))
    fireEvent.click(await screen.findByRole('button', { name: 'import.importObjects' }))
    await screen.findByText('import.noObjectsImported')
    await waitFor(() => expect(post).toHaveBeenCalledWith('/import/execute', expect.anything()))
    expect(notify.showSuccess).not.toHaveBeenCalled()
  })
})
