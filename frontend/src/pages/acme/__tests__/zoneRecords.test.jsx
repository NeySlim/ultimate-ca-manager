/** The records an operator writes by hand are copied at once, as lines a DNS server imports. */
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn() }),
  useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

import OrderDetailPanel from '../OrderDetailPanel'
import { zoneRecords } from '../zoneRecords'

const record = (name, value) => ({ dns_txt_name: name, dns_txt_value: value })
const CHALLENGES = {
  'example.com': record('_acme-challenge.example.com', 'aB3_x-9'),
  '*.example.com': record('_acme-challenge.example.com', 'zZ1'),
  'www.example.org': record('_acme-challenge.www.example.org', 'q'),
}
const ZONE = '_acme-challenge.example.com. 300 IN TXT "aB3_x-9"\n'
  + '_acme-challenge.example.com. 300 IN TXT "zZ1"\n'
  + '_acme-challenge.www.example.org. 300 IN TXT "q"\n'
const ORDER = { id: 7, domains: Object.keys(CHALLENGES), status: 'pending', challenge_type: 'dns-01', dns_provider_id: null, challenges: CHALLENGES }

describe('the records as zone lines', () => {
  it('writes absolute names, and both values of a domain and its wildcard', () => {
    expect(zoneRecords(CHALLENGES)).toBe(ZONE)
  })

  it('writes the same record once', () => {
    expect(zoneRecords({ a: record('_acme-challenge.a.example', 'v'), b: record('_acme-challenge.a.example', 'v') })).toBe('_acme-challenge.a.example. 300 IN TXT "v"\n')
  })

  it.each([
    ['a line added by the name', record('_acme-challenge.a.example. 300 IN A 192.0.2.1\nwww.a.example', 'v')],
    ['a line break at the end', record('_acme-challenge.a.example\n', 'v')],
    ['a directive', record('$INCLUDE /etc/passwd', 'v')],
    ['a quote in the value', record('_acme-challenge.a.example', 'v" "w')],
    ['a line break in the value', record('_acme-challenge.a.example', 'v\n')],
    ['no value', record('_acme-challenge.a.example', null)],
  ])('gives nothing for %s, rather than part of the records', (_, bad) => {
    expect(zoneRecords({ ...CHALLENGES, bad })).toBe('')
  })

  it('gives nothing without a record', () => {
    expect([zoneRecords(null), zoneRecords({})]).toEqual(['', ''])
  })
})

describe('the button of an order with manual DNS', () => {
  const PROVIDERS = [{ id: 1, name: 'By hand', provider_type: 'manual' }, { id: 2, name: 'Cloudflare', provider_type: 'cloudflare' }]
  const button = () => screen.queryByRole('button', { name: 'acme.copyZoneRecords' })
  const show = (order) => render(<OrderDetailPanel order={{ ...ORDER, ...order }} dnsProviders={PROVIDERS} canWrite onClose={() => {}} />)
  const writeText = vi.fn().mockResolvedValue()

  beforeEach(() => {
    writeText.mockClear()
    vi.stubGlobal('isSecureContext', true)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
  })
  afterEach(() => { vi.unstubAllGlobals(); delete navigator.clipboard })

  it('copies every record, and says so', async () => {
    show()
    await act(async () => { fireEvent.click(button()) })
    expect(writeText).toHaveBeenCalledExactlyOnceWith(ZONE)
    expect(screen.getByRole('button', { name: 'common.copied' })).toBeInTheDocument()
  })

  it('stays while the CA checks, and for the manual provider', () => {
    show({ status: 'validating', dns_provider_id: 1 })
    expect(button()).toBeInTheDocument()
  })

  it.each([
    ['UCM writes the records', { dns_provider_id: 2 }],
    ['the order is from the proxy', { is_proxy_order: true }],
    ['the challenge is a file', { challenge_type: 'http-01' }],
    ['the order is over', { status: 'issued' }],
    ['a name is not plain', { challenges: { x: record('a b.example', 'v') } }],
  ])('is absent when %s', (_, order) => {
    show(order)
    expect(button()).not.toBeInTheDocument()
  })
})
