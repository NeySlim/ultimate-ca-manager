/**
 * The SCEP requests tab is paged and filtered by the server: the page asks for
 * one page at a time, with the typed search and the chosen status.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import './pageRenderingSetup.jsx'
import { scepService } from '../../services/scep.service'
import { casService } from '../../services/cas.service'
import SCEPPage from '../SCEPPage'
import './protocolViews'

const TOTAL = 80
const row = (id) => ({ id, transaction_id: `tx${id}`, subject: `CN=dev${id}`, status: 'pending', created_at: '2026-01-01T00:00:00Z' })
const pageOf = ({ page = 1, per_page = 50 } = {}) => ({
  data: Array.from({ length: Math.max(0, Math.min(per_page, TOTAL - (page - 1) * per_page)) },
    (_, i) => row((page - 1) * per_page + i + 1)),
  meta: { total: TOTAL, page, per_page },
})

beforeEach(() => {
  Object.assign(scepService, {
    getConfig: vi.fn().mockResolvedValue({ data: {} }),
    getRequests: vi.fn(async (p) => pageOf(p)),
    getStats: vi.fn().mockResolvedValue({ data: { pending: 80, approved: 0, rejected: 0, total: 80 } }),
    getProfiles: vi.fn().mockResolvedValue({ data: [] }),
    getChallenge: vi.fn().mockResolvedValue({ data: {} }),
    getChallengeStates: vi.fn().mockResolvedValue({ data: [] }),
  })
  casService.getAll.mockResolvedValue({ data: [] })
})

describe('SCEPPage requests paging', () => {
  it('asks the server for one page, not the first fifty', async () => {
    render(<MemoryRouter initialEntries={['/scep-config?tab=requests']}><SCEPPage /></MemoryRouter>)
    await screen.findAllByText('dev1')
    const params = scepService.getRequests.mock.calls.at(-1)[0]
    expect(params).toMatchObject({ page: 1, per_page: 25 })
    expect(screen.queryByText('dev26')).toBeNull()
  })

  it('asks for the list once when the page opens, and again on refresh', async () => {
    render(<MemoryRouter initialEntries={['/scep-config?tab=requests']}><SCEPPage /></MemoryRouter>)
    await screen.findAllByText('dev1')
    await waitFor(() => expect(scepService.getStats).toHaveBeenCalledTimes(1))
    await new Promise((r) => setTimeout(r, 50))
    expect(scepService.getRequests).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'common.refresh' }))
    await waitFor(() => expect(scepService.getRequests).toHaveBeenCalledTimes(2))
  })

  it('lists every name of the open request, and the policy that holds it', async () => {
    const names = ['CN:dev1', 'DNS:db.prod.test', 'IP:192.0.2.1']
    scepService.getRequests = vi.fn(async () => ({ meta: { total: 2 }, data: [
      { ...row(1), names, held_by: { approval_id: 7, policy_name: 'Production', trigger_names: ['DNS:db.prod.test'] } }, { ...row(2), names: ['CN:dev2'], held_by: null }] }))
    scepService.getRequest = vi.fn(async () => ({ data: { terms: null, terms_error: null } }))
    render(<MemoryRouter initialEntries={['/scep-config?tab=requests']}><SCEPPage /></MemoryRouter>)
    fireEvent.click((await screen.findAllByText('dev1'))[0])
    const drawn = () => [...document.querySelectorAll('[data-name]')].map((n) => n.dataset.name)
    await waitFor(() => expect(drawn()).toEqual(['DNS:db.prod.test', 'CN:dev1', 'IP:192.0.2.1']))
    expect(screen.getByText('Production')).toBeInTheDocument()
    fireEvent.click(screen.getAllByText('dev2')[0])
    await waitFor(() => expect(drawn()).toEqual(['CN:dev2']))
    expect(screen.queryByText('Production')).toBeNull()
    expect(screen.queryByTestId('approval-names-note')).toBeNull()
  })

  it('sends the typed search to the server', async () => {
    render(<MemoryRouter initialEntries={['/scep-config?tab=requests']}><SCEPPage /></MemoryRouter>)
    await screen.findAllByText('dev1')
    fireEvent.change(screen.getByPlaceholderText('scep.searchRequests'), { target: { value: 'dev7' } })
    await waitFor(() => expect(scepService.getRequests.mock.calls.at(-1)[0]).toMatchObject({ search: 'dev7', page: 1 }))
  })

  it('keeps the answer of the last search when an older one arrives later', async () => {
    const pending = {}
    scepService.getRequests = vi.fn((p) => (p.search
      ? new Promise((resolve) => { pending[p.search] = resolve })
      : Promise.resolve(pageOf(p))))
    const reply = (name) => ({ data: [{ ...row(900), subject: `CN=${name}` }], meta: { total: 1 } })
    render(<MemoryRouter initialEntries={['/scep-config?tab=requests']}><SCEPPage /></MemoryRouter>)
    await screen.findAllByText('dev1')
    const box = screen.getByPlaceholderText('scep.searchRequests')
    fireEvent.change(box, { target: { value: 'ab' } })
    await waitFor(() => expect(pending.ab).toBeTruthy())
    fireEvent.change(box, { target: { value: 'abc' } })
    await waitFor(() => expect(pending.abc).toBeTruthy())
    pending.abc(reply('from-abc'))
    await screen.findAllByText('from-abc')
    pending.ab(reply('from-ab'))
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.queryByText('from-ab')).toBeNull()
    expect(screen.getAllByText('from-abc').length).toBeGreaterThan(0)
  })
})
