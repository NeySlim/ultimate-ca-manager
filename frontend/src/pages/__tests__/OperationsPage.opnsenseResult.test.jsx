/**
 * OPNsense import (#504): the preview says which CA rows complete a pending CA or are already
 * held; an import with messages opens a report dialog that counts the outcome and groups the
 * typed messages, an import without one ends on the success toast alone.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { notificationSpies } from './pageRenderingSetup.jsx'

import OperationsPage from '../OperationsPage'
import { opnsenseService } from '../../services/opnsense.service'

const openEntity = vi.hoisted(() => vi.fn())
vi.mock('../../hooks/useOpenEntity', async () => ({
  ...(await vi.importActual('../../hooks/useOpenEntity')), useOpenEntity: () => openEntity,
}))
// What the reader may open: resources read on every CA, and CA ids read through a limited scope (#464)
const access = vi.hoisted(() => ({ readable: ['cas', 'certificates'], scoped: {} }))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => {
    const held = (perm) => access.readable.includes(perm.split(':')[1])
    return {
      hasPermission: () => false, canRead: (r) => access.readable.includes(r), canWrite: () => false,
      canDelete: () => false, isAdmin: () => false,
      canAny: (perm) => held(perm) || (access.scoped[perm] || []).length > 0,
      canOnCa: (perm, id) => held(perm) || (access.scoped[perm] || []).includes(Number(id)),
      scopeOf: () => [], permissions: [],
    }
  },
}))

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
    openEntity.mockReturnValue(true)
    access.readable = ['cas', 'certificates']
    access.scoped = {}
    sessionStorage.clear()
    // The interpolated values are shown, so a test reads what the reader is told
    const { useTranslation } = await import('react-i18next')
    vi.spyOn(useTranslation(), 't').mockImplementation((key, opts) => (opts ? `${key}|${JSON.stringify(opts)}` : key))
  })
  afterEach(() => vi.restoreAllMocks())

  const held = Array.from({ length: 12 }, (_, i) => ({
    kind: 'held', type: 'ca', name: `appliance row ${i}`, code: 'ca_held', params: {},
    text: `CA 'appliance row ${i}' is already held as 'Held ${i}' (ID ${100 + i})`, held: { id: 100 + i, name: `Held ${i}` },
  }))
  const refused = {
    kind: 'refused', type: 'ca', name: 'Bad row', code: 'pending_key_mismatch', params: { target: 'Waiting CA' },
    text: "CA 'Bad row' not installed on 'Waiting CA': its private key does not match its certificate", held: null,
  }
  const note = {
    kind: 'note', type: 'ca', name: 'Sub row', code: 'completion_warning', params: { target: 'Sub', reason: 'Issuing CA X not found' },
    text: "CA 'Sub': Issuing CA X not found", held: null,
  }
  const messages = [...held.slice(0, 6), refused, ...held.slice(6), note]
  const report = async (result) => {
    await connect([{ id: 'a', refid: 'a', type: 'CA', name: 'Sub', selected: true }])
    opnsenseService.import.mockResolvedValueOnce(result)
    fireEvent.click(await screen.findByText(/importExport\.opnsense\.importSelected/))
    return screen.findByTestId('opnsense-report')
  }
  const k = (key, opts) => `importExport.opnsense.report.${key}|${JSON.stringify(opts)}`

  it('groups the typed messages: refusals first and shown, notices, rows already present folded', async () => {
    const dialog = await report({
      imported: { cas: 0, certificates: 1 }, cas_completed: 1, skipped: 13, errors: messages.map((m) => m.text), messages,
    })
    for (const [key, count] of [['countImported', 1], ['countCompleted', 1], ['countSkipped', 13]]) {
      expect(within(dialog).getByText(k(key, { count }))).toBeTruthy()
    }
    expect(within(dialog).getByText(k('countImported', { count: 1 })).closest('.badge').className).toContain('good')
    expect(within(dialog).getByText(k('refusedNotice', { count: 1 }))).toBeTruthy()
    const toggles = [...dialog.querySelectorAll('button[aria-expanded]')]
    expect(toggles.map((b) => b.textContent)).toEqual([
      k('groupRefused', { count: 1 }), k('groupNotes', { count: 1 }), k('groupHeld', { count: 12 })])
    expect(toggles.map((b) => b.getAttribute('aria-expanded'))).toEqual(['true', 'true', 'false'])
    // The refusal is read without a click: its row name, its type and its motif translated from the code
    const refusedRow = within(dialog).getByText('Bad row').closest('li')
    expect(refusedRow.closest('[hidden]')).toBeNull()
    expect(within(refusedRow).getByText('importExport.opnsense.report.typeCa')).toBeTruthy()
    expect(within(refusedRow).getByText(`importExport.opnsense.report.codes.pending_key_mismatch|${JSON.stringify(
      { target: 'Waiting CA', defaultValue: refused.text })}`)).toBeTruthy()
    const noteRow = within(dialog).getByText('Sub row').closest('li')
    expect(within(noteRow).getByText('Issuing CA X not found')).toBeTruthy()
    // Rows already present wait folded, then unfold on a click
    expect(within(dialog).getByText('appliance row 0').closest('[hidden]')).not.toBeNull()
    fireEvent.click(toggles[2])
    expect(toggles[2].getAttribute('aria-expanded')).toBe('true')
    expect(within(dialog).getByText('appliance row 0').closest('[hidden]')).toBeNull()
    expect(notificationSpies.showWarning).not.toHaveBeenCalled()
    expect(notificationSpies.showSuccess.mock.calls.flat().join()).not.toContain('importSuccess')
  })

  it('opens the record already holding a row and closes the report', async () => {
    const dialog = await report({ imported: { cas: 0, certificates: 0 }, skipped: 12, errors: held.map((m) => m.text), messages: held })
    expect(within(dialog).queryByText(k('refusedNotice', { count: 1 }))).toBeNull()
    expect(dialog.querySelector('.notice.warn')).toBeNull()
    fireEvent.click(within(dialog).getByRole('button', { expanded: false }))
    fireEvent.click(within(dialog).getByText(k('heldAsCa', { name: 'Held 3' })))
    expect(openEntity).toHaveBeenCalledWith('ca', 103)
    await waitFor(() => expect(screen.queryByTestId('opnsense-report')).toBeNull())
  })

  it('shows a count of zero in a neutral tone and no completed CA count at zero', async () => {
    const dialog = await report({ imported: { cas: 0, certificates: 0 }, skipped: 12, errors: held.map((m) => m.text), messages: held })
    const imported = within(dialog).getByText(k('countImported', { count: 0 })).closest('.badge')
    expect(imported.className).toContain('muted')
    expect(imported.className).not.toContain('good')
    expect(within(dialog).queryByText(/countCompleted/)).toBeNull()
  })

  it('says why the private key of a row was refused', async () => {
    const reason = 'Diffie-Hellman private keys are not supported'
    const row = { ...refused, code: 'key_refused', params: { reason }, text: `CA 'Bad row' not imported: ${reason}` }
    const dialog = await report({ imported: { cas: 0, certificates: 0 }, skipped: 1, errors: [row.text], messages: [row] })
    expect(within(dialog).getByText(new RegExp('codes\\.key_refused'))).toBeTruthy()
    expect(within(dialog).getByText(reason)).toBeTruthy()
  })

  it('does not repeat the row name in its link or its motif', async () => {
    const same = { ...held[0], name: 'Same CA [OPNsense]', held: { id: 7, name: 'Same CA' } }
    const self = { ...refused, name: 'Waiting CA' }
    const dialog = await report({ imported: { cas: 0, certificates: 0 }, skipped: 2, errors: [same.text, self.text], messages: [same, self] })
    const motif = within(dialog).getByText(`importExport.opnsense.report.codesSameTarget.pending_key_mismatch|${JSON.stringify(
      { target: 'Waiting CA', defaultValue: self.text })}`)
    expect(motif.closest('li').textContent).not.toMatch(/codes\.pending_key_mismatch/)
    fireEvent.click(within(dialog).getByRole('button', { expanded: false }))
    expect(within(dialog).queryByText(/heldAsCa/)).toBeNull()
    fireEvent.click(within(dialog).getByText('importExport.opnsense.report.openHeldCa'))
    expect(openEntity).toHaveBeenCalledWith('ca', 7)
  })

  it('says a record of the same name is already present without a link the reader cannot follow', async () => {
    access.readable = []
    const same = { ...held[0], name: 'Same CA', held: { id: 7, name: 'Same CA' } }
    const dialog = await report({ imported: { cas: 0, certificates: 0 }, skipped: 1, errors: [same.text], messages: [same] })
    fireEvent.click(within(dialog).getByRole('button', { expanded: false }))
    const row = within(dialog).getByText('Same CA').closest('li')
    expect(row.querySelector('.text-link')).toBeNull()
    expect(row.textContent).not.toMatch(/heldAsCa|openHeldCa/)
    expect(within(row).getByText(`importExport.opnsense.report.codes.ca_held|${JSON.stringify({ defaultValue: same.text })}`)).toBeTruthy()
  })

  it('names the record held without a dead link for a reader who cannot open it', async () => {
    access.readable = ['certificates']
    const dialog = await report({ imported: { cas: 0, certificates: 0 }, skipped: 12, errors: held.map((m) => m.text), messages: held })
    fireEvent.click(within(dialog).getByRole('button', { expanded: false }))
    const line = within(dialog).getByText(k('heldAsCa', { name: 'Held 3' }))
    expect(line.closest('button')).toBeNull()
    fireEvent.click(line)
    expect(openEntity).not.toHaveBeenCalled()
    expect(screen.getByTestId('opnsense-report')).toBeTruthy()
  })

  it('links the records of its read:cas scope for a reader limited to some CAs', async () => {
    access.readable = []
    access.scoped = { 'read:cas': [103] }
    const dialog = await report({ imported: { cas: 0, certificates: 0 }, skipped: 12, errors: held.map((m) => m.text), messages: held })
    fireEvent.click(within(dialog).getByRole('button', { expanded: false }))
    expect(within(dialog).getByText(k('heldAsCa', { name: 'Held 0' })).closest('button')).toBeNull()
    fireEvent.click(within(dialog).getByText(k('heldAsCa', { name: 'Held 3' })))
    expect(openEntity).toHaveBeenCalledWith('ca', 103)
    await waitFor(() => expect(screen.queryByTestId('opnsense-report')).toBeNull())
  })

  it('keeps the report open when the record could not be opened', async () => {
    openEntity.mockReturnValue(false)
    const dialog = await report({ imported: { cas: 0, certificates: 0 }, skipped: 12, errors: held.map((m) => m.text), messages: held })
    fireEvent.click(within(dialog).getByRole('button', { expanded: false }))
    fireEvent.click(within(dialog).getByText(k('heldAsCa', { name: 'Held 3' })))
    expect(openEntity).toHaveBeenCalledWith('ca', 103)
    expect(screen.getByTestId('opnsense-report')).toBeTruthy()
  })

  it('lists the lines of errors when the server sends no typed messages', async () => {
    const lines = ["CA 'x' is already held", "CA 'y' not imported: weak"]
    const dialog = await report({ imported: { cas: 0, certificates: 1 }, cas_completed: 0, skipped: 2, errors: lines })
    expect([...within(dialog).getByRole('list').querySelectorAll('li')].map((li) => li.textContent)).toEqual(lines)
    expect(dialog.querySelectorAll('button[aria-expanded]')).toHaveLength(0)
    fireEvent.click(within(dialog).getByText('common.close'))
    await waitFor(() => expect(screen.queryByTestId('opnsense-report')).toBeNull())
  })

  it('ends on the success toast alone when the import has no message', async () => {
    await connect([{ id: 'a', refid: 'a', type: 'CA', name: 'Sub', selected: true }])
    opnsenseService.import.mockResolvedValueOnce({ imported: { cas: 1, certificates: 0 }, skipped: 0, errors: [] })
    fireEvent.click(await screen.findByText(/importExport\.opnsense\.importSelected/))
    await waitFor(() => expect(notificationSpies.showSuccess).toHaveBeenCalledWith(
      `importExport.opnsense.importSuccess|${JSON.stringify({ count: 1, skipped: 0 })}`))
    expect(notificationSpies.showWarning).not.toHaveBeenCalled()
    expect(screen.queryByTestId('opnsense-report')).toBeNull()
  })

  it('names the proposed parent only when the server does (read:cas scope)', async () => {
    await connect([{ id: 'a', refid: 'a', type: 'CA', name: 'Sub', selected: true }])
    opnsenseService.import.mockResolvedValueOnce({
      imported: { cas: 2, certificates: 0 }, skipped: 0, errors: [],
      unverifiable_parents: [
        { ca_id: 4, ca_name: 'Named', candidate: { id: 3, name: 'Root' }, algorithm: 'GOST2012-256' },
        { ca_id: 5, ca_name: 'Hidden', candidate: null, algorithm: 'GOST2012-256' },
      ],
    })
    fireEvent.click(await screen.findByText(/importExport\.opnsense\.importSelected/))
    await waitFor(() => expect(notificationSpies.showWarning).toHaveBeenCalledTimes(2))
    expect(notificationSpies.showWarning.mock.calls.map(([text]) => text)).toEqual([
      `import.unverifiableParent|${JSON.stringify({ ca: 'Named', parent: 'Root', algorithm: 'GOST2012-256' })}`,
      `import.unverifiableParentUnnamed|${JSON.stringify({ ca: 'Hidden', algorithm: 'GOST2012-256' })}`,
    ])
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
