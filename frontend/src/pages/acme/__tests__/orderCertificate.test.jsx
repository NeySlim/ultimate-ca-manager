/**
 * The certificate of an ACME order on its page: its PEM alone, copied; its key copied at the click only, never
 * shown nor kept; and, before the request is sent, the sentence that says when the key and the CSR are made.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const mocks = vi.hoisted(() => ({
  getClientOrder: vi.fn(), exportCert: vi.fn(), keyPem: vi.fn(), getCert: vi.fn(), getCas: vi.fn(),
  granted: vi.fn(), keyCas: vi.fn(), showError: vi.fn(), showSuccess: vi.fn(),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError, showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() }),
  useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../../hooks', async () => ({
  usePersistedState: (await vi.importActual('../../../hooks/usePersistedState')).usePersistedState,
  useClipboard: (await vi.importActual('../../../hooks/useClipboard')).useClipboard,
  usePermission: () => {
    const hasPermission = (p) => mocks.granted(p) ?? true
    const cas = mocks.keyCas() || []
    return { hasPermission, canWrite: () => true, canDelete: () => true, canAny: (p) => hasPermission(p) || cas.length > 0, canOnCa: (p, ca) => hasPermission(p) || cas.includes(ca) }
  },
}))
vi.mock('../../../services', () => ({
  apiClient: { get: vi.fn() },
  certificatesService: { export: (...a) => mocks.exportCert(...a), exportKeyPem: (...a) => mocks.keyPem(...a), getById: (...a) => mocks.getCert(...a) },
  casService: { getAll: (...a) => mocks.getCas(...a) },
  acmeService: { getClientOrder: mocks.getClientOrder },
}))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

import OrdersView from '../client/OrdersView'
import { WithDockSlot } from '../../protocols/__tests__/withDockSlot'

const block = (body) => `-----BEGIN CERTIFICATE-----\n${body}\n-----END CERTIFICATE-----\n`
const LEAF = block('TEVBRg==')
const KEY = '-----BEGIN PRIVATE KEY-----\nc2VjcmV0\n-----END PRIVATE KEY-----\n'
const CSR = '-----BEGIN CERTIFICATE REQUEST-----\nAQID\n-----END CERTIFICATE REQUEST-----\n'
const order = (extra = {}) => ({
  id: 5, domains: ['www.example.com'], primary_domain: 'www.example.com', status: 'issued', certificate_id: 9, environment: 'production',
  challenge_type: 'dns-01', key_type: 'RSA-2048', key_source: 'generate', holds_sent_key: false, ...extra,
})
const open = async (row = order(), csr = null) => {
  mocks.getClientOrder.mockResolvedValue({ data: { ...row, csr: csr && { pem: csr, key_type: 'RSA-2048' } } })
  const data = { orders: [row], partial: null, providers: [], settings: {}, loading: false, reload: vi.fn(), setOrder: vi.fn() }
  const page = (orders) => <MemoryRouter initialEntries={['/?item=5']}><WithDockSlot><OrdersView data={{ ...data, orders }} /></WithDockSlot></MemoryRouter>
  const { rerender } = render(page([row]))
  await waitFor(() => expect(mocks.getClientOrder).toHaveBeenCalledWith(5))
  await act(async () => {})
  return (next) => rerender(page([next]))
}
const button = (name) => screen.queryByRole('button', { name })

// The browser's clipboard: an item holds promises, read when it is written (Clipboard API §7.1)
const real = { clipboard: navigator.clipboard, item: globalThis.ClipboardItem, secure: window.isSecureContext }
const define = (on, name, value) => Object.defineProperty(on, name, { value, configurable: true, writable: true })
let written
const textOf = (blob) => new Promise((done) => { const r = new FileReader(); r.onload = () => done(r.result); r.readAsText(blob) })
const browser = ({ secure = true, refuses = false } = {}) => {
  written = []
  define(window, 'isSecureContext', secure)
  globalThis.ClipboardItem = class { constructor(parts) { this.parts = parts } }
  define(navigator, 'clipboard', secure ? {
    write: vi.fn(async ([item]) => {
      if (refuses) throw new DOMException('denied', 'NotAllowedError')
      written.push(await textOf(await item.parts['text/plain']))
    }),
    writeText: vi.fn(async (text) => { if (refuses) throw new DOMException('denied', 'NotAllowedError'); written.push(text) }),
  } : undefined)
}

beforeEach(() => {
  Object.values(mocks).forEach((m) => m.mockReset())
  mocks.getCert.mockResolvedValue({ data: { id: 9, ca_id: 3, pem: LEAF, has_private_key: true } })
  mocks.keyPem.mockResolvedValue(KEY)
  browser()
})
afterEach(() => {
  define(navigator, 'clipboard', real.clipboard)
  define(window, 'isSecureContext', real.secure)
  globalThis.ClipboardItem = real.item
})

describe('the certificate of an issued order', () => {
  it('is shown, and copied', async () => {
    await open()
    expect((await screen.findByTestId('order-certificate')).textContent).toBe(LEAF)
    fireEvent.click(button('details.copyPem'))
    await waitFor(() => expect(written).toEqual([LEAF]))
    expect(button('acme.downloadCert')).toBeEnabled()
    expect(button('acme.downloadWithKey')).toBeEnabled()
  })

  it('has its actions before its text, in order; so has the CSR', async () => {
    await open(order(), CSR)
    const inOrder = (testId) => {
      const text = screen.getByTestId(testId)
      const buttons = [...text.closest('section').querySelectorAll('button')]
      for (const b of buttons) expect(b.compareDocumentPosition(text) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
      return buttons.map((b) => b.textContent)
    }
    await screen.findByTestId('order-certificate')
    expect(inOrder('order-certificate')).toEqual(['details.copyPem', 'acme.copyKey', 'acme.downloadCert', 'acme.downloadWithKey'])
    expect(inOrder('order-csr')).toEqual(['details.copyPem', 'acme.downloadCsrPem', 'acme.downloadCsrDer'])
  })

  it('is shown without the chain stored after it', async () => {
    mocks.getCert.mockResolvedValue({ data: { id: 9, pem: LEAF + block('SU5URVI='), has_private_key: true } })
    await open()
    expect((await screen.findByTestId('order-certificate')).textContent).toBe(LEAF)
  })

  it('is read again once renewed in place', async () => {
    const show = await open()
    await screen.findByTestId('order-certificate')
    mocks.getCert.mockResolvedValue({ data: { id: 9, pem: block('TkVX'), has_private_key: true } })
    show(order({ last_renewal_at: '2027-01-01T00:00:00Z' }))
    await waitFor(() => expect(screen.getByTestId('order-certificate').textContent).toBe(block('TkVX')))
  })

  it('leaves the downloads where the account may not read it', async () => {
    mocks.getCert.mockRejectedValue(Object.assign(new Error('403'), { status: 403 }))
    await open()
    expect(screen.queryByTestId('order-certificate')).toBeNull()
    expect(button('acme.copyKey')).toBeNull()
    expect(button('acme.downloadWithKey')).toBeNull()
    expect(button('acme.downloadCert')).toBeEnabled()
  })

  it('is not asked for before there is one', async () => {
    await open(order({ status: 'pending', certificate_id: null }))
    expect(mocks.getCert).not.toHaveBeenCalled()
    expect(button('acme.downloadCert')).toBeNull()
  })
})

describe('the key of an issued order', () => {
  it('is asked for at the click, goes to the clipboard, and nowhere on the page', async () => {
    await open()
    const copyKey = await screen.findByRole('button', { name: 'acme.copyKey' })
    expect(mocks.keyPem).not.toHaveBeenCalled()
    const seen = []
    const watch = new MutationObserver(() => seen.push(document.documentElement.outerHTML + [...document.querySelectorAll('textarea, input')].map((f) => f.value).join()))
    watch.observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true })
    fireEvent.click(copyKey)
    fireEvent.click(copyKey)
    await waitFor(() => expect(written).toEqual([KEY]))
    expect(await screen.findByRole('button', { name: 'common.copied' })).toBeTruthy()
    watch.disconnect()
    expect(mocks.keyPem).toHaveBeenCalledTimes(1)
    expect(mocks.keyPem).toHaveBeenCalledWith(9)
    expect(seen.length).toBeGreaterThan(0)
    expect(seen.join()).not.toContain('c2VjcmV0')
    expect(mocks.showError).not.toHaveBeenCalled()
  })

  it('is written within the click, before the server has answered', async () => {
    let answer
    mocks.keyPem.mockReturnValue(new Promise((done) => { answer = done }))
    await open()
    fireEvent.click(await screen.findByRole('button', { name: 'acme.copyKey' }))
    expect(navigator.clipboard.write).toHaveBeenCalledTimes(1)
    await act(async () => answer(KEY))
    await waitFor(() => expect(written).toEqual([KEY]))
  })

  it('gives way to the PEM copied meanwhile, without a word, and can be copied again', async () => {
    let answer
    mocks.keyPem.mockReturnValueOnce(new Promise((done) => { answer = done }))
    await open()
    fireEvent.click(await screen.findByRole('button', { name: 'acme.copyKey' }))
    fireEvent.click(button('details.copyPem'))
    await waitFor(() => expect(written).toEqual([LEAF]))
    await act(async () => { answer(KEY); await new Promise((done) => setTimeout(done, 30)) })
    expect(written).toEqual([LEAF])
    expect(button('acme.copyKey')).not.toBeNull()
    expect(mocks.showError).not.toHaveBeenCalled()
    fireEvent.click(button('acme.copyKey'))
    await waitFor(() => expect(written).toEqual([LEAF, KEY]))
  })

  const KEY_BUTTONS = ['acme.copyKey', 'acme.downloadWithKey']

  it.each([
    ['the right', () => {}],
    ['the right on its CA', () => mocks.keyCas.mockReturnValue([4])],
  ])('is neither copied nor downloaded without %s: both buttons are off and say why', async (_name, held) => {
    mocks.granted.mockImplementation((p) => p !== 'read:private_keys')
    held()
    await open()
    await screen.findByTestId('order-certificate')
    for (const name of KEY_BUTTONS) {
      expect(button(name)).toBeDisabled()
      expect(button(name)).toHaveAttribute('title', 'export.noKeyPermission')
      fireEvent.click(button(name))
    }
    expect(mocks.keyPem).not.toHaveBeenCalled()
    expect(mocks.exportCert).not.toHaveBeenCalled()
  })

  it.each([['with', () => true], ['without', (p) => p !== 'read:private_keys']])('is not offered when UCM does not hold it, %s the right', async (_name, granted) => {
    mocks.granted.mockImplementation(granted)
    mocks.getCert.mockResolvedValue({ data: { id: 9, pem: LEAF, has_private_key: false } })
    await open()
    await screen.findByTestId('order-certificate')
    for (const name of KEY_BUTTONS) expect(button(name)).toBeNull()
    expect(button('acme.downloadCert')).toBeEnabled()
  })

  it('is offered with the right on its CA only', async () => {
    mocks.granted.mockImplementation((p) => p !== 'read:private_keys')
    mocks.keyCas.mockReturnValue([3])
    await open()
    await waitFor(() => { for (const name of KEY_BUTTONS) expect(button(name)).toBeEnabled() })
  })

  it('says what the server refused', async () => {
    mocks.keyPem.mockRejectedValue(new Error('This key never leaves UCM'))
    await open()
    fireEvent.click(await screen.findByRole('button', { name: 'acme.copyKey' }))
    await waitFor(() => expect(mocks.showError).toHaveBeenCalledWith('This key never leaves UCM'))
    expect(written).toEqual([])
    expect(button('common.copied')).toBeNull()
  })

  it('says that the browser refused the clipboard, and shows no key', async () => {
    browser({ refuses: true })
    await open()
    fireEvent.click(await screen.findByRole('button', { name: 'acme.copyKey' }))
    await waitFor(() => expect(mocks.showError).toHaveBeenCalledWith('acme.copyKeyRefused'))
    expect(document.documentElement.outerHTML).not.toContain('c2VjcmV0')
  })

  it('is not even asked for on a page without HTTPS', async () => {
    browser({ secure: false })
    await open()
    fireEvent.click(await screen.findByRole('button', { name: 'acme.copyKey' }))
    await waitFor(() => expect(mocks.showError).toHaveBeenCalledWith('acme.copyKeyNeedsHttps'))
    expect(mocks.keyPem).not.toHaveBeenCalled()
  })
})

describe('the request of an order not sent yet', () => {
  const waiting = (extra = {}) => order({ status: 'pending', certificate_id: null, ...extra })

  it.each(['pending', 'processing', 'validating', 'ready'])('says when UCM makes the key and the CSR: %s', async (status) => {
    await open(waiting({ status }))
    expect(screen.getByText('acme.csrMadeLater')).toBeTruthy()
    expect(screen.getByText('acme.orderCsr')).toBeTruthy()
  })

  it('a reused key is made then too, the first time', async () => {
    await open(waiting({ key_source: 'reuse', source_certificate_id: null }))
    expect(screen.getByText('acme.csrMadeLater')).toBeTruthy()
  })

  it.each([
    ['sent by an earlier version, which kept no CSR', { status: 'processing', holds_sent_key: true }],
    ['issued by an earlier version', { status: 'issued', certificate_id: 9 }],
    ['valid at the CA', { status: 'valid' }],
    ['closed', { status: 'invalid' }],
    ['with the key of another certificate', { key_source: 'reuse', source_certificate_id: 4 }],
    ['of a client of the proxy', { is_proxy_order: true }],
  ])('says nothing for an order %s', async (_name, extra) => {
    await open(waiting(extra))
    expect(screen.queryByText('acme.csrMadeLater')).toBeNull()
    expect(screen.queryByText('acme.orderCsr')).toBeNull()
  })

  it('says nothing beside a CSR, nor before the order is read', async () => {
    await open(waiting({ key_source: 'csr', key_type: null }), CSR)
    expect(screen.getByTestId('order-csr').textContent).toBe(CSR)
    expect(screen.queryByText('acme.csrMadeLater')).toBeNull()
  })

  it('says nothing when the order could not be read', async () => {
    mocks.getClientOrder.mockRejectedValue(new Error('network'))
    const data = { orders: [waiting()], partial: null, providers: [], settings: {}, loading: false, reload: vi.fn(), setOrder: vi.fn() }
    render(<MemoryRouter initialEntries={['/?item=5']}><WithDockSlot><OrdersView data={data} /></WithDockSlot></MemoryRouter>)
    await waitFor(() => expect(mocks.getClientOrder).toHaveBeenCalled())
    await act(async () => {})
    expect(screen.queryByText('acme.csrMadeLater')).toBeNull()
  })
})
