/**
 * The manual SCEP queue: what a request issues is read before it is approved, and what was read is sent back.
 */
import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import './pageRenderingSetup.jsx'
import { scepService } from '../../services/scep.service'

vi.doMock('../../hooks', async (orig) => ({
  ...(await orig()),
  usePermission: () => ({ canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true }),
}))

const TERMS = {
  digest: 'd1', kind: 'leaf', cert_type: 'code_signing', issuer: 'CN=Devices CA', subject: 'CN=device.test', names: ['CN:device.test', 'DNS:other.test'],
  key_type: 'EC-P256', key_usage: [], key_usage_as_usual: true, extensions: [], critical: [], validity_seconds: 365 * 86400, ends_with_ca: false,
  extended_key_usage: [{ oid: '1.3.6.1.5.5.7.3.3', name: 'codeSigning', sensitive: true }],
}
let SCEPPage
beforeAll(async () => { SCEPPage = (await import('../SCEPPage')).default })
beforeEach(() => {
  Object.assign(scepService, {
    getConfig: vi.fn().mockResolvedValue({ data: { enabled: true } }),
    getRequests: vi.fn().mockResolvedValue({ data: [{ id: 5, status: 'pending', subject: 'CN=device.test', transaction_id: 'txn', created_at: '2026-01-01T00:00:00Z' }] }),
    getStats: vi.fn().mockResolvedValue({ data: {} }),
    getProfiles: vi.fn().mockResolvedValue({ data: [] }),
    getChallenge: vi.fn().mockResolvedValue({ data: {} }),
    getRequest: vi.fn(),
    approveRequest: vi.fn().mockResolvedValue({ data: {} }),
  })
})
const open = async () => {
  render(<MemoryRouter initialEntries={['/scep']}><SCEPPage /></MemoryRouter>)
  fireEvent.click((await screen.findAllByText('device.test'))[0])
  return { section: await screen.findByTestId('scep-terms'), button: screen.getByRole('button', { name: 'scep.approve' }) }
}

describe('SCEPPage: what a waiting request issues', () => {
  it('approves nothing before it is read, then sends what was read', async () => {
    let answer
    scepService.getRequest.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    const { section, button } = await open()
    expect(button).toBeDisabled()
    answer({ data: { id: 5, status: 'pending', terms: TERMS, terms_error: null } })
    await waitFor(() => expect(button).toBeEnabled())
    expect(within(section).getByText('approvals.terms.usage.codeSigning').className).toMatch(/warning/)
    expect(section).toHaveTextContent('DNS:other.test')
    fireEvent.click(button)
    await waitFor(() => expect(scepService.approveRequest).toHaveBeenCalledWith(5, 'd1'))
  })

  it('reads again terms that changed meanwhile', async () => {
    scepService.getRequest.mockResolvedValueOnce({ data: { terms: TERMS } }).mockResolvedValue({ data: { terms: { ...TERMS, digest: 'd2' } } })
    scepService.approveRequest.mockRejectedValueOnce(Object.assign(new Error('changed'), { data: { type: 'urn:ucm:problem:approval-terms-changed' } }))
    const { button } = await open()
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    await waitFor(() => expect(scepService.getRequest).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    await waitFor(() => expect(scepService.approveRequest).toHaveBeenLastCalledWith(5, 'd2'))
  })

  it('says why it cannot be told', async () => {
    scepService.getRequest.mockResolvedValue({ data: { terms: null, terms_error: 'The CA is offline' } })
    const { section } = await open()
    expect(await within(section).findByTestId('terms-error')).toHaveTextContent('The CA is offline')
  })

  it('says that it renews', async () => {
    scepService.getRequests.mockResolvedValue({ data: [{ id: 5, status: 'pending', renewal: true, subject: 'CN=device.test', transaction_id: 'txn', created_at: '2026-01-01T00:00:00Z' }] })
    scepService.getRequest.mockResolvedValue({ data: { terms: TERMS } })
    const { section } = await open()
    expect(section).toHaveTextContent('approvals.requestType.renewal')
  })
})
