/**
 * The key and the CSR of an ACME order: shown with its origin, copied and downloaded in PEM and DER; a CSR
 * the CA refused said on the order, which is then finished (or renewed) with another key, never by itself.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const mocks = vi.hoisted(() => ({
  getClientOrder: vi.fn(), finalizeOrder: vi.fn(), renewOrder: vi.fn(), checkOrderStatus: vi.fn(), apiGet: vi.fn(), downloadBlob: vi.fn(), copy: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), exportCert: vi.fn(), granted: vi.fn(), keyCas: vi.fn(), getCert: vi.fn(), getCas: vi.fn(),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, values) => (values?.key ? `${key}:${values.key}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: mocks.showError, showInfo: mocks.showInfo, showWarning: mocks.showWarning, showConfirm: mocks.showConfirm }),
  useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../../hooks', async () => ({
  usePersistedState: (await vi.importActual('../../../hooks/usePersistedState')).usePersistedState,
  useClipboard: () => ({ copy: vi.fn() }),
  usePermission: () => {
    const hasPermission = (p) => mocks.granted(p) ?? true
    const cas = mocks.keyCas() || []
    return { hasPermission, canWrite: () => true, canDelete: () => true, canAny: (p) => hasPermission(p) || cas.length > 0, canOnCa: (p, ca) => hasPermission(p) || cas.includes(ca) }
  },
}))
vi.mock('../../../hooks/useClipboard', () => ({ useClipboard: () => ({ copy: mocks.copy, isCopied: () => false }) }))
vi.mock('../../../services', () => ({
  apiClient: { get: mocks.apiGet },
  policiesService: { getEffective: vi.fn().mockResolvedValue({ data: {} }) },
  certificatesService: { export: (...a) => mocks.exportCert(...a), getById: (...a) => mocks.getCert(...a) },
  casService: { getAll: (...a) => mocks.getCas(...a) },
  acmeService: { getClientOrder: mocks.getClientOrder, finalizeOrder: mocks.finalizeOrder, renewOrder: mocks.renewOrder, checkOrderStatus: mocks.checkOrderStatus },
}))
vi.mock('../../../lib/utils', async () => ({ ...(await vi.importActual('../../../lib/utils')), downloadBlob: mocks.downloadBlob }))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

import OrdersView from '../client/OrdersView'
import LocalOrdersTab from '../LocalOrdersTab'
import { WithDockSlot } from '../../protocols/__tests__/withDockSlot'
import { policiesService } from '../../../services'
import { clickOnceShown } from '../../../test/clickOnceShown'

const PEM = '-----BEGIN CERTIFICATE REQUEST-----\nAQID\n-----END CERTIFICATE REQUEST-----\n'
const REFUSAL = { type: 'urn:ietf:params:acme:error:badCSR', detail: 'unsupported curve', status: 400, key_type: 'EC-BP256', csr_refused: true }
const order = (extra = {}) => ({
  id: 5, domains: ['www.example.com'], primary_domain: 'www.example.com', status: 'ready', environment: 'production', challenge_type: 'http-01',
  key_type: 'EC-BP256', key_source: 'generate', can_change_key: false, finalize_problem: null, ...extra,
})
const refused = (extra = {}) => order({ finalize_problem: REFUSAL, can_change_key: true, error_message: 'server words', ...extra })

const open = async (row, detail = { ...row, csr: { pem: PEM, key_type: row.key_type } }, settings = {}) => {
  mocks.getClientOrder.mockResolvedValue({ data: detail })
  const data = { orders: [row], partial: null, providers: [], settings, loading: false, reload: vi.fn(), setOrder: vi.fn() }
  render(<MemoryRouter initialEntries={['/?item=5']}><WithDockSlot><OrdersView data={data} /></WithDockSlot></MemoryRouter>)
  await waitFor(() => expect(mocks.getClientOrder).toHaveBeenCalledWith(5))
  return data
}
const fact = (term) => [...document.querySelectorAll('dl.kv > div.row')].find((r) => r.querySelector('dt').textContent === term)?.querySelector('dd').textContent
const button = (name) => screen.queryByRole('button', { name })
const saved = async () => {
  const [blob, name] = mocks.downloadBlob.mock.calls.at(-1)
  const buffer = await new Promise((done) => { const r = new FileReader(); r.onload = () => done(r.result); r.readAsArrayBuffer(blob) })
  return { name, bytes: [...new Uint8Array(buffer)] }
}

beforeEach(() => { Object.values(mocks).forEach((m) => m.mockReset()); mocks.getCert.mockResolvedValue({ data: null }) })

describe('the download of the certificate of an order', () => {
  it.each([['acme.downloadCert', false], ['acme.downloadWithKey', true]])('%s asks for the chain, and for the key when it says so', async (label, includeKey) => {
    const gap = { position: 'upper', missing_issuer: 'CN=Example Root' }
    mocks.exportCert.mockResolvedValue(Object.assign(new Blob(['pem']), { chainGap: gap }))
    await open(order({ status: 'issued', certificate_id: 9 }))
    fireEvent.click(await screen.findByRole('button', { name: label }))
    // The names certificatesService.export reads: the ones of the API were ignored
    await waitFor(() => expect(mocks.exportCert).toHaveBeenCalledWith(9, 'pem', { includeKey, includeChain: true }))
    await waitFor(() => expect(mocks.showWarning).toHaveBeenCalledWith('export.chainGap.upper'))
  })

  it('with its key is off, and says why, without the right to export a key', async () => {
    mocks.granted.mockImplementation((p) => p !== 'read:private_keys')
    await open(order({ status: 'issued', certificate_id: 9 }))
    const withKey = await screen.findByRole('button', { name: 'acme.downloadWithKey' })
    expect(withKey).toBeDisabled()
    expect(withKey).toHaveAttribute('title', 'export.noKeyPermission')
    fireEvent.click(withKey)
    expect(mocks.exportCert).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'acme.downloadCert' })).toBeEnabled()
  })

  it.each([
    ['the CA of the certificate', { ca_id: 3 }, true], ['its CA by reference', { caref: 'ref-3' }, true],
    ['another CA', { ca_id: 4 }, false], ['no CA of UCM', {}, false], ['a certificate it may not read', null, false],
  ])('with its key follows a right held on some CAs only: %s', async (_name, cert, allowed) => {
    mocks.granted.mockImplementation((p) => p !== 'read:private_keys')
    mocks.keyCas.mockReturnValue([3])
    mocks.getCas.mockResolvedValue({ data: [{ id: 3, refid: 'ref-3' }] })
    if (cert) mocks.getCert.mockResolvedValue({ data: { id: 9, ...cert } })
    else mocks.getCert.mockRejectedValue(Object.assign(new Error('403'), { status: 403 }))
    await open(order({ status: 'issued', certificate_id: 9 }))
    await waitFor(() => expect(mocks.getCert).toHaveBeenCalledWith(9))
    const withKey = await screen.findByRole('button', { name: 'acme.downloadWithKey' })
    if (allowed) await waitFor(() => expect(withKey).toBeEnabled())
    else {
      await new Promise((done) => setTimeout(done, 20))
      expect(withKey).toBeDisabled()
    }
  })
})

describe('the key and the CSR of an order', () => {
  it('shows the key type, where the key comes from, and the CSR to copy and download', async () => {
    await open(order())
    expect((await screen.findByTestId('order-csr')).textContent).toBe(PEM)
    expect(fact('acme.orderKey')).toBe('Brainpool P256r1acme.keyOriginGenerate')
    fireEvent.click(button('details.copyPem'))
    expect(mocks.copy).toHaveBeenCalledWith(PEM, 'csr')
    fireEvent.click(button('acme.downloadCsrPem'))
    expect(await saved()).toEqual({ name: 'www.example.com.csr', bytes: [...new TextEncoder().encode(PEM)] })
    fireEvent.click(button('acme.downloadCsrDer'))
    expect(await saved()).toEqual({ name: 'www.example.com.der', bytes: [1, 2, 3] })
  })

  it.each([
    [{ key_source: 'reuse' }, 'Brainpool P256r1acme.keyOriginReuse'],
    [{ key_source: 'csr', key_type: null }, 'RSA 2048acme.keyOriginCsr'],
    [{ is_proxy_order: true, key_type: null }, 'RSA 2048acme.keyOriginClient'],
  ])('names the origin of the key of %o', async (extra, words) => {
    await open(order(extra), { ...order(extra), csr: { pem: PEM, key_type: 'RSA-2048' } })
    await waitFor(() => expect(fact('acme.orderKey')).toBe(words))
  })

  it('shows nothing empty on an order from before', async () => {
    const before = order({ status: 'issued', certificate_id: 9 })
    await open(before, { ...before, csr: null })
    expect(screen.queryByTestId('order-csr')).toBeNull()
    expect(screen.queryByText('acme.orderCsr')).toBeNull()
  })

  it('reads the CSR of a local order in its detail', async () => {
    const local = { id: 7, domain: '*.example.com', account: 'acct', status: 'Valid', method: 'DNS-01' }
    mocks.apiGet.mockImplementation(async (url) => (url === '/acme/orders/7' ? { data: { ...local, csr: { pem: PEM, key_type: 'EC-P256' } } }
      : { data: { items: [local], meta: { page: 1, per_page: 50, total: 1 } } }))
    render(<MemoryRouter initialEntries={['/?item=7']}><WithDockSlot><LocalOrdersTab /></WithDockSlot></MemoryRouter>)
    expect((await screen.findByTestId('order-csr')).textContent).toBe(PEM)
    expect(fact('acme.orderKey')).toBe('ECDSA P-256')
    fireEvent.click(button('acme.downloadCsrPem'))
    expect((await saved()).name).toBe('wildcard.example.com.csr')
  })
})

it('checks again an order the CA did not find, whose key is kept', async () => {
  const data = await open(order({ status: 'error', error_message: 'not found, key kept' }))
  expect(screen.getByText('not found, key kept')).toBeTruthy()
  mocks.checkOrderStatus.mockResolvedValue({ data: { status: 'issued' } })
  fireEvent.click(button('acme.checkStatus'))
  await waitFor(() => expect(data.reload).toHaveBeenCalled())
  expect(mocks.checkOrderStatus).toHaveBeenCalledWith(5)
})

describe('a CSR the CA refused', () => {
  it.each([refused(), order({ status: 'error' })])('still waits for action when a link opens it', async (row) => {
    mocks.getClientOrder.mockResolvedValue({ data: row })
    const data = { orders: [row], partial: null, providers: [], loading: false, reload: vi.fn(), setOrder: vi.fn() }
    render(<MemoryRouter initialEntries={['/?order=5']}><WithDockSlot><OrdersView data={data} /></WithDockSlot></MemoryRouter>)
    await screen.findAllByText(row.status === 'error' ? 'common.error' : 'acme.stateCsrRefused')
    await waitFor(() => expect(mocks.getClientOrder).toHaveBeenCalledTimes(2))
    expect(mocks.showInfo).not.toHaveBeenCalled()
  })

  it('says the type, the detail and the key sent, once, and offers another key instead of the same again', async () => {
    await open(refused())
    const words = screen.getByTestId('csr-refused').textContent
    for (const part of ['acme.csrRefusedKey:Brainpool P256r1', 'unsupported curve', '(badCSR)', 'acme.csrRefusedChange']) expect(words).toContain(part)
    expect(screen.queryByText('server words')).toBeNull()
    expect(screen.getAllByText('acme.stateCsrRefused').length).toBeGreaterThan(1)  // never « ready », in the list nor the dock
    expect(button('acme.finalize')).toBeNull()
    expect(button('acme.chooseAnotherKey')).not.toBeNull()
  })

  it.each([
    ['the default of the settings', 'RSA-4096', 'EC-BP256', 'RSA-4096'],
    ['another when the default was refused', 'RSA-2048', 'RSA-2048', 'EC-P384'],
    ['another when the default is a Brainpool key', 'EC-BP384', 'EC-BP256', 'EC-P384'],
    ['another when the default is an ML-DSA key', 'ML-DSA-65', 'EC-BP256', 'EC-P384'],
    ['another without a default', undefined, 'EC-BP256', 'EC-P384'],
    ['never the one refused', undefined, 'EC-P384', 'EC-P256'],
  ])('opens on %s', async (_case, byDefault, key_type, proposed) => {
    const row = refused({ key_type, finalize_problem: { ...REFUSAL, key_type } })
    await open(row, row, { key_type: byDefault })
    fireEvent.click(button('acme.chooseAnotherKey'))
    const list = screen.getByLabelText('acme.keyType')
    expect(list.value).toBe(proposed)
    // One name for a key, the list's: the detail does not write another
    expect([...list.options].map((o) => o.textContent)).toContain(fact('acme.orderKey').replace('acme.keyOriginGenerate', ''))
    expect(mocks.finalizeOrder).not.toHaveBeenCalled()
  })

  it('finalizes the same order with the type chosen', async () => {
    const data = await open(refused())
    fireEvent.click(button('acme.chooseAnotherKey'))
    fireEvent.change(screen.getByLabelText('acme.keyType'), { target: { value: 'EC-P256' } })
    mocks.finalizeOrder.mockResolvedValue({ data: {} })
    const done = order({ status: 'issued', key_type: 'EC-P256', certificate_id: 3 })
    mocks.getClientOrder.mockResolvedValue({ data: done })
    fireEvent.click(button('acme.sendToCa'))
    await waitFor(() => expect(data.setOrder).toHaveBeenCalledWith(done))
    expect(mocks.finalizeOrder).toHaveBeenCalledWith(5, { key_type: 'EC-P256' })
    expect(mocks.renewOrder).not.toHaveBeenCalled()
    await waitFor(() => expect(screen.queryByTestId('change-order-key')).toBeNull())
    expect(screen.queryByTestId('csr-refused')).toBeNull()  // the dock shows the order as it is now
  })

  it('sends the key shown once FIPS mode withdraws the one chosen', async () => {
    let answer
    policiesService.getEffective.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    mocks.finalizeOrder.mockResolvedValue({ data: {} })
    try {
      await open(refused())
      fireEvent.click(button('acme.chooseAnotherKey'))
      const list = screen.getByLabelText('acme.keyType')
      fireEvent.change(list, { target: { value: 'ML-DSA-65' } })
      let shown
      const clicked = clickOnceShown(() => ![...list.options].some((o) => o.value === 'ML-DSA-65'), () => { shown = list.value; return button('acme.sendToCa') })
      answer({ data: { fips: true } })
      await clicked
      await waitFor(() => expect(mocks.finalizeOrder).toHaveBeenCalled())
      expect(shown).toBe('EC-P384')
      expect(mocks.finalizeOrder).toHaveBeenCalledWith(5, { key_type: shown })
    } finally {
      policiesService.getEffective.mockResolvedValue({ data: {} })
    }
  })

  it('renews with the type chosen when the refused CSR was a renewal’s', async () => {
    await open(refused({ status: 'issued', certificate_id: 3 }))
    expect(button('acme.renewNow')).toBeNull()
    expect(screen.getByTestId('csr-refused').textContent).toContain('acme.csrRefusedRenew')
    fireEvent.click(button('acme.chooseAnotherKey'))
    fireEvent.change(screen.getByLabelText('acme.keyType'), { target: { value: 'RSA-2048' } })
    mocks.renewOrder.mockResolvedValue({ data: {} })
    fireEvent.click(button('acme.sendToCa'))
    await waitFor(() => expect(mocks.renewOrder).toHaveBeenCalledWith(5, { key_type: 'RSA-2048' }))
  })

  const unsure = (extra = {}) => refused({ can_send_again: true, finalize_problem: { ...REFUSAL, type: 'urn:ietf:params:acme:error:malformed' }, ...extra })

  it.each([
    [unsure(), 'finalizeOrder', false],
    [unsure({ status: 'issued', certificate_id: 3, renewal_enabled: true }), 'renewOrder', true],
    [unsure({ status: 'issued', certificate_id: 3, renewal_enabled: false }), 'renewOrder', false],
  ])('sends the same request again when the key may not be the reason', async (row, call, daily) => {
    await open(row)
    expect(screen.getByTestId('csr-refused').textContent.includes('acme.csrRefusedDaily')).toBe(daily)
    expect(button('acme.chooseAnotherKey').className).toContain('primary')
    expect(button('acme.sendSameRequest').className).not.toContain('primary')
    mocks[call].mockResolvedValue({ data: {} })
    fireEvent.click(button('acme.sendSameRequest'))
    await waitFor(() => expect(mocks[call]).toHaveBeenCalledWith(5, undefined))
  })

  it('does not offer the same request when the CA named the CSR', async () => {
    await open(refused())
    expect(button('acme.sendSameRequest')).toBeNull()
  })

  it.each([['reuse', true], ['generate', false]])('says that the key of the certificate is replaced (%s)', async (key_source, told) => {
    await open(refused({ key_source }))
    fireEvent.click(button('acme.chooseAnotherKey'))
    expect(Boolean(screen.queryByText('acme.changeKeyReuse'))).toBe(told)
  })

  it('keeps the dialog, the choice and the CSR pasted until the CA takes them', async () => {
    const row = refused({ key_source: 'csr', key_type: null })
    await open(row, row)
    fireEvent.click(button('acme.provideAnotherCsr'))
    fireEvent.change(screen.getByLabelText('acme.csrPem'), { target: { value: PEM } })
    mocks.finalizeOrder.mockRejectedValueOnce(new Error('names do not match'))
    fireEvent.click(button('acme.sendToCa'))
    await waitFor(() => expect(mocks.showError).toHaveBeenCalledWith('names do not match'))
    await waitFor(() => expect(button('acme.sendToCa').disabled).toBe(false))
    expect(screen.getByLabelText('acme.csrPem').value).toBe(PEM)
    mocks.finalizeOrder.mockResolvedValue({ data: {} })
    fireEvent.click(button('acme.sendToCa'))
    await waitFor(() => expect(screen.queryByTestId('change-order-key')).toBeNull())
  })

  it('keeps the type sent as the choice, although the CA refused it too', async () => {
    await open(refused())
    fireEvent.click(button('acme.chooseAnotherKey'))
    mocks.finalizeOrder.mockRejectedValue(new Error('refused again'))
    mocks.getClientOrder.mockResolvedValue({ data: refused({ key_type: 'EC-P384', finalize_problem: { ...REFUSAL, key_type: 'EC-P384' } }) })
    fireEvent.click(button('acme.sendToCa'))
    await waitFor(() => expect(fact('acme.orderKey')).toContain('ECDSA P-384'))
    expect(screen.getByLabelText('acme.keyType').value).toBe('EC-P384')
  })

  it('asks another CSR of an order placed with one', async () => {
    await open(refused({ key_source: 'csr', key_type: null }))
    fireEvent.click(button('acme.provideAnotherCsr'))
    fireEvent.change(screen.getByLabelText('acme.csrPem'), { target: { value: `${PEM}\n` } })
    mocks.finalizeOrder.mockResolvedValue({ data: {} })
    fireEvent.click(button('acme.sendToCa'))
    await waitFor(() => expect(mocks.finalizeOrder).toHaveBeenCalledWith(5, { csr_pem: PEM.trim() }))
  })

  it('shows on the dock the refusal the button just met', async () => {
    await open(order())
    mocks.finalizeOrder.mockRejectedValue(new Error('refused'))
    mocks.getClientOrder.mockResolvedValue({ data: refused() })
    fireEvent.click(button('acme.finalize'))
    expect(await screen.findByTestId('csr-refused')).toBeTruthy()
  })

  it.each([
    [{ status: 'invalid', can_change_key: false }, 'acme.csrRefusedOver'],
    [{ opened_by_renewal: true, can_change_key: false }, 'acme.csrRefusedRenewal'],
  ])('offers no key where none can be chosen: %o', async (extra, words) => {
    await open(refused(extra))
    expect(screen.getByTestId('csr-refused').textContent).toContain(words)
    expect(button('acme.chooseAnotherKey')).toBeNull()
  })
})

it.each([
  [{ status: 'gone', order: { status: 'error', error_message: 'replaced since' } }, 'showWarning', 'replaced since'],
  [{ status: 'gone', order: { status: 'invalid', error_message: 'gone at the CA' } }, 'showError', 'gone at the CA'],
  [{ status: 'invalid', order: { status: 'invalid', error_message: 'CAA forbids it' } }, 'showError', 'CAA forbids it'],
  [{ status: 'invalid', order: { status: 'invalid', error_message: null } }, 'showError', 'acme.orderInvalid'],
  [{ status: 'processing', order: { status: 'processing', error_message: 'an older failure' } }, 'showWarning', 'acme.orderStillProcessing'],
])('says after a status check what the order says: %o', async (data, how, words) => {
  await open(order({ status: 'error' }))
  mocks.checkOrderStatus.mockResolvedValue({ data })
  fireEvent.click(button('acme.checkStatus'))
  await waitFor(() => expect(mocks[how]).toHaveBeenCalledWith(words))
})

it.each([[true, true], [false, false]])('says before a deletion that a key sent to the CA goes too (%s)', async (holds_sent_key, told) => {
  await open(order({ holds_sent_key }))
  mocks.showConfirm.mockResolvedValue(false)
  fireEvent.click(screen.getByRole('button', { name: /moreActions/ }))
  fireEvent.click(await screen.findByRole('menuitem', { name: 'common.delete' }))
  await waitFor(() => expect(mocks.showConfirm).toHaveBeenCalled())
  expect(mocks.showConfirm.mock.calls[0][0].includes('acme.deleteOrderHoldsKey')).toBe(told)
})
