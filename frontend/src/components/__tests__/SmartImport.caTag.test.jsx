/**
 * Smart import (#499): one tag for the CAs imported, offered once the analysis found a CA, sent only
 * when it is given and a CA is kept.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key }),
  initReactI18next: { type: '3rdParty', init: () => {} },
  Trans: ({ children }) => children,
}))
vi.mock('../../contexts/NotificationContext', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }),
}))
const post = vi.hoisted(() => vi.fn())
const cas = vi.hoisted(() => vi.fn())
vi.mock('../../services', () => ({ apiClient: { post }, casService: { getAll: cas } }))

import { SmartImportWidget } from '../SmartImport'

const OBJECTS = [
  { type: 'certificate', index: 0, subject: 'CN=Leaf,O=Example', is_ca: false },
  { type: 'certificate', index: 1, subject: 'CN=Partner Root,O=Example', is_ca: true },
  { type: 'certificate', index: 2, subject: 'CN=Partner Issuing', is_ca: true },
]

async function preview(objects = OBJECTS) {
  post.mockImplementation(async (url) => (url === '/import/analyze'
    ? { data: { objects, chains: [], matching: {}, validation: {} } }
    : { data: { success: true, errors: [], warnings: [] } }))
  render(<SmartImportWidget />)
  fireEvent.change(screen.getByPlaceholderText('import.pastePemPlaceholder'), { target: { value: '-----BEGIN CERTIFICATE-----' } })
  fireEvent.click(screen.getByRole('button', { name: 'import.analyze' }))
  await screen.findByText('import.importOptions')
}
const execute = async () => {
  fireEvent.click(screen.getByRole('button', { name: 'import.importObjects' }))
  await waitFor(() => expect(post).toHaveBeenCalledWith('/import/execute', expect.anything()))
  return post.mock.calls.find(([url]) => url === '/import/execute')[1].options
}

const field = () => screen.queryByLabelText('cas.tag.label')

describe('smart import: the tag of the CAs', () => {
  beforeEach(() => {
    post.mockReset()
    cas.mockReset()
    cas.mockResolvedValue({ data: [{ id: 1, effective_tag: 'Prod' }, { id: 2, effective_tag: null }] })
  })

  it('is not offered without a CA, nor once the CAs are left out', async () => {
    await preview([OBJECTS[0]])
    expect(field()).toBeNull()
    expect(cas).not.toHaveBeenCalled()
  })

  it('suggests the tags known and sends the one given', async () => {
    await preview()
    await waitFor(() => expect(document.querySelectorAll('datalist option')).toHaveLength(1))
    fireEvent.change(field(), { target: { value: ' Client A ' } })
    expect((await execute()).ca_tag).toBe('Client A')
  })

  it('sends none when none is given', async () => {
    await preview()
    expect(await execute()).not.toHaveProperty('ca_tag')
  })

  it('sends none, and hides the field, when no CA is imported', async () => {
    await preview()
    fireEvent.change(field(), { target: { value: 'Client A' } })
    fireEvent.click(screen.getByLabelText('import.importCAs'))
    expect(field()).toBeNull()
    expect(await execute()).not.toHaveProperty('ca_tag')
  })

  it('works without the list of CAs', async () => {
    cas.mockRejectedValue(new Error('403'))
    await preview()
    fireEvent.change(field(), { target: { value: 'Client A' } })
    expect((await execute()).ca_tag).toBe('Client A')
  })
})
