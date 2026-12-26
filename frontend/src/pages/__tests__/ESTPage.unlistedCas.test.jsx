/**
 * The default CA picker and the label mapping of the EST page list the CAs
 * able to sign, keep the saved ones visible and count the others (#426).
 */
import { MemoryRouter } from 'react-router'
import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ getConfig: vi.fn(), getAll: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (key === 'cas.level.option' ? opts.name : opts?.count !== undefined ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn() }),
}))
vi.mock('../../hooks', () => ({
  usePermission: () => ({ hasPermission: () => true, canWrite: () => true }),
  useClipboard: () => ({ copy: vi.fn() }),
}))
vi.mock('../../services', () => ({
  estService: { getConfig: mocks.getConfig, getStats: vi.fn().mockResolvedValue({ data: {} }) },
  casService: { getAll: mocks.getAll },
}))
// A native select exposes the options and the helper text that the real one hides in a portal.
vi.mock('../../components', async (orig) => ({
  ...(await orig()),
  ResponsiveLayout: ({ children }) => <div>{children}</div>,
}))

import ESTPage from '../ESTPage'
import './protocolViews'

const CAS = [
  { id: 1, refid: 'ca-sign', name: 'Signing CA', has_private_key: true },
  { id: 2, refid: 'ca-keyless', name: 'Keyless root', certificate_only: true, has_private_key: false },
  { id: 3, refid: 'ca-offline', name: 'Offline CA', has_private_key: true, offline: true },
]

async function renderPage(config) {
  mocks.getConfig.mockResolvedValue({ data: { enabled: true, ...config } })
  mocks.getAll.mockResolvedValue({ data: CAS })
  render(<MemoryRouter initialEntries={['/est-config?tab=config']}><ESTPage /></MemoryRouter>)
  return {
    caField: (await screen.findByRole('combobox', { name: 'common.issuingCA' })).closest('.field'),
    labels: await screen.findByRole('group', { name: 'est.labels' }),
  }
}

const caLabels = (field) => within(field).getAllByRole('option').filter((o) => o.value !== '').map((o) => o.textContent)
// The CAs a label row may map to: the options of its select (one row is enough)
const labelOptions = (box) => within(box).getAllByRole('combobox')[0] && [...within(box).getAllByRole('combobox')[0].options].filter((o) => o.value !== '').map((o) => o.textContent)

describe('ESTPage CA pickers (#426)', () => {
  it('default CA: offers only the CA that can sign and counts the others', async () => {
    const { caField } = await renderPage({})
    expect(caLabels(caField)).toEqual(['Signing CA'])
    expect(caField).toHaveTextContent('cas.notListedForSigning:2')
  })

  it('default CA: keeps the saved CA without a key listed and counts one less', async () => {
    const { caField } = await renderPage({ ca_id: 2 })
    expect(caLabels(caField)).toEqual(['Signing CA', 'Keyless root'])
    expect(caField).toHaveTextContent('cas.notListedForSigning:1')
  })

  it('labels: offers only the CA that can sign and counts the others', async () => {
    const { labels } = await renderPage({ labels: { web: { ca_refid: 'ca-sign', ca_name: 'Signing CA' } } })
    expect(labelOptions(labels)).toEqual(['Signing CA'])
    expect(labels).toHaveTextContent('cas.notListedForSigning:2')
  })

  it('labels: flattens the loaded mapping and keeps a label CA without a key listed', async () => {
    const { labels } = await renderPage({
      labels: { web: { ca_refid: 'ca-sign', ca_name: 'Signing CA' }, lab: { ca_refid: 'ca-keyless', ca_name: 'Keyless root' } },
    })
    expect(within(labels).getAllByRole('textbox').map((i) => i.value)).toEqual(['web', 'lab'])
    expect(within(labels).getAllByRole('combobox').map((s) => s.value)).toEqual(['ca-sign', 'ca-keyless'])
    expect(labelOptions(labels)).toEqual(['Signing CA', 'Keyless root'])
    expect(labels).toHaveTextContent('cas.notListedForSigning:1')
  })
})

describe('ESTPage default CA with EST off (#522)', () => {
  const select = (field) => within(field).getByRole('combobox')

  it('stays editable while a CA is saved, so that the CA can be released', async () => {
    const { caField } = await renderPage({ enabled: false, ca_id: 1 })
    expect(select(caField)).not.toBeDisabled()
    // Still editable once emptied and not yet saved
    fireEvent.change(select(caField), { target: { value: '' } })
    expect(select(caField).value).toBe('')
    expect(select(caField)).not.toBeDisabled()
  })

  it('is greyed with the other settings while none is saved', async () => {
    const { caField } = await renderPage({ enabled: false })
    expect(select(caField)).toBeDisabled()
  })
})
