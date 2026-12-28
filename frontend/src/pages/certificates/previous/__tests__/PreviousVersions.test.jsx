/** The previous versions of a certificate: listed with their state, opened, and a planned revocation cancelled. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const svc = vi.hoisted(() => ({ getVersions: vi.fn(), cancelPlannedRevocation: vi.fn() }))
const rights = vi.hoisted(() => ({ write: true }))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key, o) => (o?.serial || o?.name ? `${key}:${o.serial || o.name}` : key) }) }))
vi.mock('../../../../services/certificates.service', () => ({ certificatesService: svc }))
vi.mock('../../../../contexts/NotificationContext', () => ({ useNotification: () => notify }))
vi.mock('../../../../hooks', () => ({ usePermission: () => ({ hasPermission: () => rights.write }) }))
vi.mock('../../../../hooks/useCertificateCa', () => ({ useCertificateCaId: () => null }))

import { PreviousVersionNotice, PreviousVersions } from '../PreviousVersions'

const LATER = '2099-05-01T12:00:00Z'
const PLANNED = { id: 8, serial_number: '255', valid_to: LATER, replaced_at: '2026-12-01T00:00:00Z', planned_revocation_at: LATER, old_certificate_policy: 'after_days' }
const REVOKED = { id: 7, serial_number: '254', valid_to: LATER, replaced_at: '2026-11-01T00:00:00Z', revoked: true, revoked_at: '2026-11-02T00:00:00Z' }
const CERT = { id: 5, previous_versions: { total: 2, valid: 1 } }
const KEEP = { name: 'previousVersions.keep' }

describe('PreviousVersions', () => {
  beforeEach(() => { vi.clearAllMocks(); rights.write = true; svc.getVersions.mockResolvedValue({ data: [PLANNED, REVOKED] }) })

  it('shows nothing and asks nothing for a certificate never renewed', () => {
    const { container } = render(<PreviousVersions cert={{ id: 5, previous_versions: { total: 0, valid: 0 } }} />)
    expect(container).toBeEmptyDOMElement()
    expect(svc.getVersions).not.toHaveBeenCalled()
  })

  it('lists each with its state, opens it, and keeps the one whose revocation is planned', async () => {
    const onOpen = vi.fn()
    svc.cancelPlannedRevocation.mockResolvedValue({ data: {} })
    render(<PreviousVersions cert={CERT} onOpen={onOpen} />)
    await screen.findByText(/previousVersions\.state\.planned/)
    expect(screen.getByText(/previousVersions\.state\.revoked/)).toBeInTheDocument()
    fireEvent.click(document.querySelector('[data-version="7"] .text-link'))
    expect(onOpen).toHaveBeenCalledWith(7)
    expect(screen.getAllByRole('button', KEEP)).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', KEEP))
    await waitFor(() => expect(svc.cancelPlannedRevocation).toHaveBeenCalledWith(8))
    await waitFor(() => expect(svc.getVersions).toHaveBeenCalledTimes(2))
  })

  it('offers no cancellation to a reader, and says a list it could not read', async () => {
    rights.write = false
    const { unmount } = render(<PreviousVersions cert={CERT} />)
    await screen.findByText(/previousVersions\.state\.planned/)
    expect(screen.queryByRole('button', KEEP)).toBeNull()
    unmount()
    svc.getVersions.mockRejectedValue(new Error('no'))
    render(<PreviousVersions cert={CERT} />)
    expect(await screen.findByText(/inspector\.loadFailed/)).toBeInTheDocument()
  })

  it('says a certificate its enrolment replaced is replaced, and nothing on a current one', () => {
    const { container, rerender } = render(<PreviousVersionNotice cert={{ id: 5, archived: true }} />)
    expect(screen.getByText('certificates.archivedMark')).toBeInTheDocument()
    rerender(<PreviousVersionNotice cert={{ id: 5, archived: false }} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('tells of which certificate a replaced one is the previous version', () => {
    const onOpen = vi.fn()
    render(<PreviousVersionNotice cert={{ ...PLANNED, version_of_id: 5, current_version: { id: 5, common_name: 'web.example.test' } }} onOpen={onOpen} />)
    expect(screen.getByText(/previousVersions\.of:web\.example\.test/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'previousVersions.openCurrent' }))
    expect(onOpen).toHaveBeenCalledWith(5)
  })
})
