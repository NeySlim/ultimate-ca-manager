/**
 * A certificate under a revoked CA (#479): « Valide » is never shown alone, a red mark in words says
 * the CA is revoked (name and date in its tooltip, read aloud too); the Chaîne tab warns first and
 * marks the revoked CA with its date and reason; Aperçu says it under the validity.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import en from '../../../i18n/locales/en.json'

const lookup = (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), en)
const t = (key, opts) => {
  const vars = typeof opts === 'object' && opts ? opts : {}
  const template = lookup(key) ?? (typeof opts === 'string' ? opts : key)
  return String(template).replace(/\{\{(\w+)\}\}/g, (_m, name) => (vars[name] ?? `{{${name}}}`))
}
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t }) }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ hasPermission: () => false, canWrite: () => false }) }))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }) }))
vi.mock('../../../services', () => ({ casService: { getAll: vi.fn(() => Promise.resolve({ data: [] })) }, certificatesService: {}, truststoreService: {} }))
vi.mock('../../../services/acme.service', () => ({ acmeService: { getClientOrders: vi.fn() } }))
vi.mock('../../../components/deploy/CertDeploySection', () => ({ CertDeploySection: () => null }))
vi.mock('../../../lib/utils', async (actual) => ({ ...(await actual()), formatDate: (d) => (d ? `day(${String(d).slice(0, 10)})` : '-') }))

import { CertBadge } from '../CertBadge'
import { ChainPanel } from '../inspector/ChainPanel'
import { OverviewPanel } from '../inspector/OverviewPanel'
import { certificateColumns } from '../certificateRows'
import { chainNodes, chainRevocation } from '../../../lib/certificateDetail'

const REVOKED_CA = { id: 3, refid: 'r-sub', name: 'Issuing CA', revoked_at: '2026-11-01T10:00:00Z', revoke_reason: 'cACompromise' }
const sound = {
  id: 7, common_name: 'web.example.com', subject: 'CN=web.example.com', status: 'valid', revoked: false,
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2030-01-01T00:00:00Z', issuer_name: 'Issuing CA',
  chain_status: { status: 'complete', completeness: 'complete', revoked_ca: null, trust_anchor: 'Root CA', chain: [
    { name: 'Issuing CA', type: 'managed_ca', revoked: false }, { name: 'Root CA', type: 'managed_ca', revoked: false }] },
}
const under = {
  ...sound,
  chain_status: { status: 'revoked', completeness: 'complete', revoked_ca: REVOKED_CA, trust_anchor: 'Root CA', chain: [
    { name: 'Issuing CA', type: 'managed_ca', revoked: true, revoked_at: REVOKED_CA.revoked_at, revoke_reason: 'cACompromise' },
    { name: 'Root CA', type: 'managed_ca', revoked: false }] },
}
// The list row carries the revocation alone
const listRow = { ...sound, chain_status: { status: 'revoked', revoked_ca: REVOKED_CA } }

describe('the state of a certificate under a revoked CA', () => {
  it('reads the revocation from the detail and from the list row', () => {
    expect(chainRevocation(sound)).toBeNull()
    expect(chainRevocation(under)).toEqual({ status: 'revoked', ca: REVOKED_CA })
    expect(chainRevocation(listRow)).toEqual({ status: 'revoked', ca: REVOKED_CA })
    expect(chainRevocation({ ...sound, chain_status: null })).toBeNull()
  })

  it('never shows « Valid » alone: a red mark in words names the CA and its date', () => {
    render(<CertBadge cert={listRow} t={t} />)
    expect(screen.getByText('Valid')).toBeInTheDocument()
    const mark = screen.getByTestId('chain-revoked-mark')
    expect(mark).toHaveClass('chip', 'bad')
    expect(mark).toHaveTextContent('CA revoked')
    const said = 'Issuing CA was revoked on day(2026-11-01) (CA compromise)'
    expect(mark).toHaveAttribute('title', said)
    // Read aloud, not only hovered
    expect(mark.querySelector('.sr-only')).toHaveTextContent(said)
  })

  it('says a looping chain is broken', () => {
    render(<CertBadge cert={{ ...sound, chain_status: { status: 'broken', revoked_ca: null } }} t={t} />)
    const mark = screen.getByTestId('chain-revoked-mark')
    expect(mark).toHaveTextContent('Chain broken')
    expect(mark.getAttribute('title')).toBe(en.certificates.chainRevoked.brokenHint)
  })

  it('adds nothing to a sound certificate nor to a revoked one', () => {
    const { container } = render(<><CertBadge cert={sound} t={t} /><CertBadge cert={{ ...listRow, revoked: true, status: 'revoked' }} t={t} /></>)
    expect(container.querySelector('[data-testid="chain-revoked-mark"]')).toBeNull()
  })

  it('shows the mark in the state column of the list', () => {
    const state = certificateColumns(t).find((c) => c.id === 'status')
    render(<table><tbody><tr><td>{state.cell(listRow)}</td></tr></tbody></table>)
    expect(screen.getByTestId('chain-revoked-mark')).toHaveTextContent('CA revoked')
  })
})

describe('the Chaîne tab under a revoked CA', () => {
  it('warns first that the chain no longer validates, naming the CA, its date and reason', () => {
    render(<ChainPanel cert={under} title="web.example.com" />)
    const warning = screen.getByTestId('chain-revoked-warning')
    expect(warning).toHaveTextContent('This chain no longer validates. Issuing CA was revoked on day(2026-11-01) (CA compromise)')
    // Before the boxes
    expect(warning.compareDocumentPosition(screen.getByTestId('certificate-chain')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('marks the revoked CA with its state, date and reason, the root keeping its role', () => {
    render(<ChainPanel cert={under} title="web.example.com" />)
    const boxes = [...screen.getByTestId('certificate-chain').querySelectorAll('.chain-box:not(.selected)')]
    const [root, issuing] = boxes
    expect(issuing).toHaveClass('revoked')
    expect(within(issuing).getByText(/Revoked · day\(2026-11-01\) · CA compromise/)).toBeInTheDocument()
    expect(root).not.toHaveClass('revoked')
    expect(root).toHaveTextContent('Root CA')
    expect(chainNodes(under).map((n) => [n.role, n.revoked])).toEqual([['root', false], ['intermediate', true]])
  })

  it('draws a sound chain as before', () => {
    render(<ChainPanel cert={sound} title="web.example.com" />)
    expect(screen.queryByTestId('chain-revoked-warning')).toBeNull()
    expect(document.querySelector('.chain-box.revoked')).toBeNull()
  })
})

describe('Aperçu under a revoked CA', () => {
  it('says the chain no longer validates under the validity and marks the CA in the small chain', () => {
    render(<OverviewPanel cert={under} title="web.example.com" />)
    expect(screen.getByTestId('chain-revoked-notice')).toHaveTextContent('This chain no longer validates. Issuing CA was revoked')
    const issuing = [...document.querySelectorAll('.chain-mini > li')][1]
    expect(within(issuing).getByText('Revoked')).toHaveClass('bad')
  })

  it('says nothing of the kind for a sound chain', () => {
    render(<OverviewPanel cert={sound} title="web.example.com" />)
    expect(screen.queryByTestId('chain-revoked-notice')).toBeNull()
  })
})
