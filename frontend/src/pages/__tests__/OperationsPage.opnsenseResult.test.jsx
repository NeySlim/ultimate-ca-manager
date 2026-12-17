/**
 * OPNsense import (#504): the preview says which CA rows complete a pending CA or are already
 * held, and the end message counts completed CAs and shows each refused row.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { notificationSpies } from './pageRenderingSetup.jsx'

import OperationsPage from '../OperationsPage'
import { opnsenseService } from '../../services/opnsense.service'

const mount = () => render(<MemoryRouter initialEntries={['/operations']}><OperationsPage /></MemoryRouter>)

async function connect(items) {
  opnsenseService.test.mockResolvedValueOnce({ stats: { cas: items.length, certificates: 0 }, items })
  mount()
  fireEvent.change(screen.getByPlaceholderText('importExport.opnsense.hostPlaceholder'), { target: { value: '192.0.2.10' } })
  fireEvent.change(screen.getByLabelText('importExport.opnsense.apiKeyLabel'), { target: { value: 'k' } })
  fireEvent.change(screen.getByLabelText('importExport.opnsense.apiSecretLabel'), { target: { value: 's' } })
  fireEvent.click(screen.getByText('common.testConnection'))
  await waitFor(() => expect(opnsenseService.test).toHaveBeenCalledTimes(1))
}

describe('OperationsPage: OPNsense import result and preview', () => {
  beforeEach(async () => {
    vi.clearAllMocks()
    sessionStorage.clear()
    // The interpolated values are shown, so a test reads what the reader is told
    const { useTranslation } = await import('react-i18next')
    vi.spyOn(useTranslation(), 't').mockImplementation((key, opts) => (opts ? `${key}|${JSON.stringify(opts)}` : key))
  })
  afterEach(() => vi.restoreAllMocks())

  it('counts a completed pending CA and shows each refused row as a warning', async () => {
    await connect([{ id: 'a', refid: 'a', type: 'CA', name: 'Sub', selected: true }])
    opnsenseService.import.mockResolvedValueOnce({
      imported: { cas: 0, certificates: 1 }, cas_completed: 1, skipped: 2,
      errors: ["CA 'x' not installed on 'Sub': its private key does not match its certificate", "CA 'y' is already held"],
    })
    fireEvent.click(await screen.findByText(/importExport\.opnsense\.importSelected/))
    await waitFor(() => expect(notificationSpies.showSuccess).toHaveBeenCalledWith(
      `importExport.opnsense.importSuccess|${JSON.stringify({ count: 2, skipped: 2 })}`))
    expect(notificationSpies.showWarning).toHaveBeenCalledWith(
      "CA 'x' not installed on 'Sub': its private key does not match its certificate")
    expect(notificationSpies.showWarning).toHaveBeenCalledWith("CA 'y' is already held")
  })

  it('announces a pending CA completed and a CA already held in the preview', async () => {
    await connect([
      { id: 'a', refid: 'a', type: 'CA', name: 'Row A', selected: true, status: 'completes', target: 'Waiting CA' },
      { id: 'b', refid: 'b', type: 'CA', name: 'Row B', selected: true, status: 'held', target: 'Held CA' },
      { id: 'c', refid: 'c', type: 'CA', name: 'Row C', selected: true, status: 'held', target: null },
      { id: 'd', refid: 'd', type: 'CA', name: 'Row D', selected: true },
    ])
    await screen.findByText(/Row A/)
    expect(screen.getByText(`importExport.opnsense.completesPending|${JSON.stringify({ name: 'Waiting CA' })}`))
      .toBeTruthy()
    expect(screen.getByText(`importExport.opnsense.alreadyHeldAs|${JSON.stringify({ name: 'Held CA' })}`))
      .toBeTruthy()
    expect(screen.getAllByText('importExport.opnsense.alreadyHeld')).toHaveLength(1)
    expect(screen.queryAllByText(/importExport\.opnsense\.(completesPending|alreadyHeld)/)).toHaveLength(3)
  })
})
