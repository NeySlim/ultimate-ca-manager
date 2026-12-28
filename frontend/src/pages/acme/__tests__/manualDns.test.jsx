/** An order whose TXT record the operator writes: what to do is said, and nothing leaves before they confirm. */
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn() }),
  useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
vi.mock('../../../services', () => ({ acmeService: { getClientSettings: vi.fn().mockResolvedValue({ data: {} }) } }))

import OrderDetailPanel, { writtenByHand } from '../OrderDetailPanel'
import RequestCertificateForm from '../RequestCertificateForm'

const PROVIDERS = [{ id: 1, name: 'By hand', provider_type: 'manual' }, { id: 2, name: 'Cloudflare', provider_type: 'cloudflare' }]
const ORDER = { id: 7, domains: ['a.example.com'], status: 'pending', challenge_type: 'dns-01', dns_provider_id: null,
  challenges: { 'a.example.com': { dns_txt_name: '_acme-challenge.a.example.com', dns_txt_value: 'v' } } }

describe('a DNS-01 order with manual DNS', () => {
  it('knows which orders wait for the operator', () => {
    expect([null, 1, 2].map((dns_provider_id) => writtenByHand({ ...ORDER, dns_provider_id }, PROVIDERS))).toEqual([true, true, false])
    expect(writtenByHand({ ...ORDER, challenge_type: 'http-01' }, PROVIDERS)).toBe(false)
    expect(writtenByHand({ ...ORDER, is_proxy_order: true }, PROVIDERS)).toBe(false)
  })

  it('asks for the confirmation beside the record, and starts the verification with it', () => {
    const verify = vi.fn()
    const panel = (order) => <OrderDetailPanel order={order} dnsProviders={PROVIDERS} canWrite onVerifyChallenge={verify} onClose={() => {}} />
    const { rerender } = render(panel(ORDER))
    expect(screen.getByTestId('acme-by-hand')).toHaveTextContent('acme.recordAddedHint')
    fireEvent.click(screen.getByRole('button', { name: 'acme.recordAdded' }))
    expect(verify).toHaveBeenCalledWith(ORDER)
    // While the CA checks it, the record stays readable and nothing asks for the confirmation again
    rerender(panel({ ...ORDER, status: 'validating' }))
    expect(screen.getByText('_acme-challenge.a.example.com')).toBeInTheDocument()
    expect(screen.queryByTestId('acme-by-hand')).not.toBeInTheDocument()
    rerender(panel({ ...ORDER, dns_provider_id: 2 }))
    expect(screen.queryByTestId('acme-by-hand')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'acme.verifyChallenge' })).toBeInTheDocument()
  })

  it('says before the request that UCM will wait', () => {
    const form = (providers) => <RequestCertificateForm key={providers.length} onSubmit={() => {}} onPreflight={() => {}} onCancel={() => {}} dnsProviders={providers}
      defaultEnvironment="staging" defaultEmail="x@example.com" />
    const { rerender } = render(form([]))
    expect(screen.getByText('acme.manualDnsHelper')).toBeInTheDocument()
    rerender(form([{ ...PROVIDERS[1], is_default: true }]))
    expect(screen.getByText('acme.dnsProviderHelper')).toBeInTheDocument()
  })
})
