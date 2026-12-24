/**
 * A key recovery request in typed rows: its state a pill, its reason and the decision's note on long rows, a missing
 * requester an absence, the certificate a link to it as an approval's is.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k) => k, i18n: { language: 'en' } }) }))
const openEntity = vi.fn()
vi.mock('../../../hooks/useOpenEntity', () => ({ useOpenEntity: () => openEntity }))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ hasPermission: () => true, username: 'bob' }) }))

import { formatDate } from '../../../lib/utils'
import { RecoveryLog, RecoveryPanel } from '../KeyRecoveryDetail'

const REQ = {
  id: 12, cert_id: 7, cert_cn: 'vault.example.com', requested_by: null, requested_at: '2026-11-20T10:00:00Z', status: 'approved',
  reason: 'The holder left the company and the mailbox must be read for the audit of the quarter',
  decided_by: 'carol', decided_at: '2026-11-21T09:00:00Z', decision_note: 'Approved after the call with the legal department',
}
const row = (term) => [...document.querySelectorAll('dl.kv > div.row')].find((r) => r.querySelector('dt')?.textContent === term)

describe('the key recovery panel', () => {
  it('types the facts of a request and of its decision', () => {
    render(<RecoveryPanel req={REQ} />)
    expect(document.querySelector('dl.props')).toBeNull()
    expect(document.querySelectorAll('dl.kv')).toHaveLength(2)
    expect(row('approvals.work.detail.state').querySelector('dd.v .badge')).not.toBeNull()
    expect(row('keyRecovery.reason')).toHaveClass('long')
    expect(row('keyRecovery.work.dialog.note')).toHaveClass('long')
    const requester = row('approvals.requester').querySelector('dd')
    expect(requester).toHaveClass('absent')
    expect(requester).toHaveTextContent('—')
    expect(row('approvals.work.detail.id').querySelector('dd.v .mono')).toHaveTextContent('#12')
    fireEvent.click(row('keyRecovery.work.certificate').querySelector('dd.v button.text-link'))
    expect(openEntity).toHaveBeenCalledWith('certificate', 7)
    expect(screen.queryByText('keyRecovery.work.recoveredBy')).toBeNull()
    expect(row('keyRecovery.work.validUntil')).toBeUndefined()
  })

  it('says until when the approval stands or stood (#520)', () => {
    const expires_at = '2026-11-28T09:00:00Z'
    const { rerender } = render(<RecoveryPanel req={{ ...REQ, expires_at }} />)
    expect(row('keyRecovery.work.validUntil').querySelector('dd')).toHaveTextContent(formatDate(expires_at, { time: true }))
    rerender(<RecoveryPanel req={{ ...REQ, status: 'expired', expires_at }} />)
    expect(row('approvals.work.detail.state')).toHaveTextContent('keyRecovery.status.expired')
    expect(row('keyRecovery.work.validUntil')).toBeDefined()
  })

  it('ends the log of an expired approval on its deadline', () => {
    const expires_at = '2026-11-28T09:00:00Z'
    const { rerender } = render(<RecoveryLog req={{ ...REQ, status: 'expired', expires_at }} />)
    const titles = () => screen.getAllByText(/^keyRecovery\.work\.log\./).map((e) => e.textContent)
    expect(titles()).toEqual(['keyRecovery.work.log.expired', 'keyRecovery.work.log.approved', 'keyRecovery.work.log.requested'])
    rerender(<RecoveryLog req={{ ...REQ, expires_at }} />)
    expect(titles()).toEqual(['keyRecovery.work.log.approved', 'keyRecovery.work.log.requested'])
  })
})
