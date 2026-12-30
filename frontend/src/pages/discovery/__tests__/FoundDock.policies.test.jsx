/**
 * The found certificate's Extensions name a CA/Browser Forum validation type translated, with its OID (#477).
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }), initReactI18next: { type: '3rdParty', init: () => {} } }))
vi.mock('../../../hooks/useOpenEntity', () => ({ useOpenEntity: () => () => {} }))
vi.mock('../../../services', () => ({
  discoveryService: {
    getById: () => Promise.resolve({ data: { extensions: { certificate_policies: { policies: [{ oid: '2.23.140.1.2.1', name: 'domain-validated' }] } } } }),
  },
}))

import { FoundDock, FoundPill } from '../DiscoveryDocks'

describe('FoundDock, certificate policies', () => {
  it('translates a validation type and keeps its OID', async () => {
    render(<FoundDock cert={{ id: 7, status: 'valid', subject: 'CN=web.example' }} onClose={() => {}} />)
    expect(await screen.findByText(/templates\.validation\.types\.dv \(2\.23\.140\.1\.2\.1\)/)).toBeInTheDocument()
    expect(screen.queryByText(/domain-validated/)).toBeNull()
  })
})

describe('an endpoint that still serves a replaced certificate', () => {
  it('reads as a previous version, not as one not in inventory', () => {
    const { rerender } = render(<FoundPill cert={{ status: 'managed', previous_version_of: { id: 5, name: 'web', replaced_at: '2026-12-01T00:00:00Z' } }} />)
    expect(screen.getByText('previousVersions.one')).toBeInTheDocument()
    rerender(<FoundPill cert={{ status: 'managed', previous_version_of: null }} />)
    expect(screen.getByText('discovery.found.state.managed')).toBeInTheDocument()
  })
})
