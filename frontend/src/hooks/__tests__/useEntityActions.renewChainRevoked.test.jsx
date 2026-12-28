/** Renew is not offered under a revoked or broken own chain, which the server refuses; a revoked CA seen
 * only on a served cross path leaves it, as the overview does (#479). */
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import en from '../../i18n/locales/en.json'

const lookup = (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), en)
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, opts) => lookup(key) ?? (typeof opts === 'string' ? opts : key) }),
  initReactI18next: { type: '3rdParty', init: () => {} },
  Trans: ({ children }) => children,
}))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(),
    showConfirm: vi.fn(async () => true), showPrompt: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: ['*'] }) }))
vi.mock('../../components/CertificateLintModal', () => ({ CertificateLintModal: () => null }))

import { ActionsHarness } from '../../test/ActionsHarness'

const ALLOW = { canWrite: () => true, canDelete: () => true, hasPermission: () => true }
const cert = (chain_status) => ({
  id: 4, common_name: 'leaf.example.com', subject: 'CN=leaf.example.com', serial_number: '42',
  valid_to: '2030-01-01T00:00:00Z', source: 'manual', revoked: false, has_private_key: true, chain_status,
})

describe('renew under a revoked chain', () => {
  it.each([null, { status: 'complete', revoked_ca: null }])('is offered on a sound chain (%j)', (chain) => {
    render(<ActionsHarness entity={cert(chain)} permissions={ALLOW} />)
    expect(screen.queryByText(en.common.renew)).not.toBeNull()
  })

  it.each(['revoked', 'broken'])('is not offered when the own chain is %s', (status) => {
    render(<ActionsHarness entity={cert({ status, revoked_ca: null, own_chain: true })} permissions={ALLOW} />)
    expect(screen.queryByText(en.common.renew)).toBeNull()
    // Duplicate, which issues from another CA, stays
    expect(screen.queryByText(en.certificates.duplicate.action)).not.toBeNull()
  })

  it('is offered when the revoked CA is only on the served cross path', () => {
    render(<ActionsHarness entity={cert({ status: 'revoked', revoked_ca: null, own_chain: false })} permissions={ALLOW} />)
    expect(screen.queryByText(en.common.renew)).not.toBeNull()
  })

  it('is not offered on a certificate a renewal already replaced', () => {
    render(<ActionsHarness entity={{ ...cert(null), version_of_id: 3 }} permissions={ALLOW} />)
    expect(screen.queryByText(en.common.renew)).toBeNull()
    expect(screen.queryByText(en.common.export)).not.toBeNull()
  })
})
