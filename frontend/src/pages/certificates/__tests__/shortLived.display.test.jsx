/**
 * A short-lived certificate in the list and the inspector (#477): what is left in hours and minutes,
 * the end with its hour, « expiring » only in the last third of its life, the « Short-lived »
 * mark that says so, and a revocation said to stay in UCM.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import en from '../../../i18n/locales/en.json'

const lookup = (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), en)
const t = (key, opts) => {
  const vars = typeof opts === 'object' && opts ? opts : {}
  const plural = vars.count !== undefined ? lookup(`${key}_${vars.count === 1 ? 'one' : 'other'}`) : undefined
  const template = plural ?? lookup(key) ?? key
  return String(template).replace(/\{\{(\w+)\}\}/g, (_m, name) => (vars[name] ?? `{{${name}}}`))
}
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t }) }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ hasPermission: () => false }) }))
vi.mock('../../../services', () => ({ certificatesService: { getById: vi.fn() } }))
vi.mock('../../../services/acme.service', () => ({ acmeService: { getClientOrders: vi.fn() } }))
vi.mock('../../../components/deploy/CertDeploySection', () => ({ CertDeploySection: () => null }))

import { OverviewPanel } from '../inspector/OverviewPanel'
import { CertBadge, ExpiryCell } from '../CertBadge'
import { ShortLivedMark } from '../ShortLivedMark'
import { certificateColumns } from '../certificateRows'
import { RevokeDialog } from '../dialogs/RevokeDialog'

const NOW = Date.parse('2026-12-06T12:10:00Z')
// Issued at 12:00 for an hour: notBefore backdated 15 minutes
const HOUR = { id: 9, common_name: 'short.example.com', subject: 'CN=short.example.com', status: 'expiring',
  valid_from: '2026-12-06T11:45:00Z', valid_to: '2026-12-06T13:00:00Z', no_rev_avail: true }

beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'] }); vi.setSystemTime(NOW) })
afterEach(() => { vi.useRealTimers() })

describe('in the list', () => {
  it('reads what is left in minutes and the end with its hour', () => {
    render(<ExpiryCell row={HOUR} t={t} />)
    expect(screen.getByText('50 min')).toBeInTheDocument()
    expect(document.querySelector('.expiry-cell').textContent).toMatch(/\d{1,2}:\d{2}/)
  })

  it('is valid in the first two thirds of its life though the server says expiring, expiring after', () => {
    const { rerender } = render(<CertBadge cert={HOUR} t={t} />)
    expect(screen.getByText(en.common.valid)).toBeInTheDocument()
    vi.setSystemTime(Date.parse('2026-12-06T12:40:00Z'))
    rerender(<CertBadge cert={{ ...HOUR }} t={t} />)
    expect(screen.getByText(en.certificates.views.expiring)).toBeInTheDocument()
  })

  it('marks a certificate of 7 days or less « Short-lived » after its name, with its rule', () => {
    const name = certificateColumns(t).find((c) => c.id === 'name')
    const { rerender } = render(<div>{name.extra(HOUR)}</div>)
    const mark = () => screen.queryByTestId('short-lived-badge')
    expect(mark()).toHaveTextContent('Short-lived')
    // Its last third starts at 12:35 UTC
    expect(mark().title).toMatch(/reads “To renew” from .*(35)/)
    expect(mark().title).toContain(en.certificates.shortLived.noRevocation)
    rerender(<div>{name.extra({ ...HOUR, no_rev_avail: undefined })}</div>)
    expect(mark().title).not.toContain(en.certificates.shortLived.noRevocation)
    rerender(<ShortLivedMark item={{ valid_from: '2026-12-01T00:00:00Z', valid_to: '2027-12-01T00:00:00Z', no_rev_avail: false }} t={t} />)
    expect(mark()).toBeNull()
  })
})

describe('in the inspector', () => {
  const validity = () => screen.getByText(en.inspector.cert.validity).closest('section')

  it('reads what is left in minutes and says from when it is to renew, before the last third', () => {
    render(<OverviewPanel cert={HOUR} title="short" />)
    expect(validity().querySelector('.validity-head strong')).toHaveTextContent('50 min')
    expect(validity().querySelector('.validity-head strong')).not.toHaveClass('warn')
    expect(validity().querySelector('.mini-notice')).toHaveTextContent('It reads “To renew” from')
  })

  it('warns in the last third of its life with the time left in words', () => {
    vi.setSystemTime(Date.parse('2026-12-06T12:40:00Z'))
    render(<OverviewPanel cert={HOUR} title="short" />)
    expect(validity().querySelector('.validity-head strong')).toHaveClass('warn')
    expect(validity().querySelector('.mini-notice')).toHaveTextContent('Renewal due within the next 20 minutes.')
  })

  it('says a revoked noRevAvail certificate is revoked in UCM only', () => {
    render(<OverviewPanel cert={{ ...HOUR, revoked: true, status: 'revoked' }} title="short" />)
    expect(validity().querySelector('.mini-notice')).toHaveTextContent(en.inspector.cert.revokedLocalNotice)
  })

  it('says no OCSP answer carries it under a CA UCM does not sign for', () => {
    render(<OverviewPanel cert={{ ...HOUR, revoked: true, status: 'revoked', ocsp_answers_revocation: false }} title="short" />)
    expect(validity().querySelector('.mini-notice')).toHaveTextContent(en.inspector.cert.revokedLocalUnansweredNotice)
  })
})

describe('the revocation of a noRevAvail certificate', () => {
  it('says what it changes, and never that a CRL lists it', () => {
    const { rerender } = render(<RevokeDialog open certificate={{ ...HOUR, ocsp_answers_revocation: true }} onClose={() => {}} onConfirm={() => {}} />)
    expect(screen.getByTestId('revoke-effect')).toHaveTextContent(en.revocation.effect.shortOcsp)
    expect(screen.getByRole('dialog')).not.toHaveTextContent('CRL')
    rerender(<RevokeDialog open certificate={{ ...HOUR, ocsp_answers_revocation: false }} onClose={() => {}} onConfirm={() => {}} />)
    expect(screen.getByTestId('revoke-effect')).toHaveTextContent(en.revocation.effect.shortLocal)
    expect(screen.getByRole('dialog')).not.toHaveTextContent('CRL')
  })

  it('once revoked, the inspector says the responder answers', () => {
    expect(en.inspector.cert.revokedLocalNotice).toMatch(/answers revoked if asked/)
  })
})
