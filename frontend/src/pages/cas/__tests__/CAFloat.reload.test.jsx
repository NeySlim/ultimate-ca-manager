/**
 * #474: a CA window moved to a CA the list does not hold yet (the duplicate it just created) keeps its
 * skeleton while the list is read again, and says the load failed only when the reread lacks it too.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, act } from '@testing-library/react'

const m = vi.hoisted(() => ({ cas: vi.fn(), said: [] }))

vi.mock('react-i18next', () => ({
  // Every text a render asks for, even one replaced before the screen shows it
  useTranslation: () => ({ t: (key) => { m.said.push(key); return key }, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../hooks', () => ({ usePermission: () => ({ canRead: () => false }) }))
vi.mock('../../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
vi.mock('../../../services', () => ({
  casService: { getAll: (...a) => m.cas(...a) },
  crlService: { getOcspStatus: vi.fn() },
}))
vi.mock('../../../components/atelier/Skeleton', () => ({ SkeletonPanel: () => <p>skeleton</p> }))
vi.mock('../CASide', () => ({ CASide: ({ ca }) => <p>side {ca.id}</p> }))
vi.mock('../useCrossLinks', () => ({ useCrossLinks: () => ({}) }))
vi.mock('../../certificates/IssueCertificateDialog', () => ({ IssueCertificateDialog: () => null }))

import CAFloat from '../CAFloat'

const OLD = [{ id: 3, refid: 'r3', descr: 'CA 3' }]
const NEW = [...OLD, { id: 7, refid: 'r7', descr: 'CA 3 copy' }]

describe('a CA window moved to a CA just created', () => {
  beforeEach(() => { m.cas.mockReset(); m.said.length = 0 })

  it('shows its skeleton, never the load failure, while the list is read again', async () => {
    let release
    m.cas.mockResolvedValueOnce({ data: OLD }).mockReturnValueOnce(new Promise((r) => { release = r }))
    const { rerender } = render(<CAFloat ids={['3']} idPrefix="t" />)
    await screen.findByText('side 3')
    rerender(<CAFloat ids={['7']} idPrefix="t" />)
    await waitFor(() => expect(m.cas).toHaveBeenCalledTimes(2))
    expect(screen.getByText('skeleton')).toBeTruthy()
    release({ data: NEW })
    await screen.findByText('side 7')
    expect(m.said).not.toContain('inspector.loadFailed')
  })

  it('says the load failed once the reread lacks it too', async () => {
    m.cas.mockResolvedValue({ data: OLD })
    render(<CAFloat ids={['9']} idPrefix="t" />)
    await screen.findByText('inspector.loadFailed')
    expect(m.cas).toHaveBeenCalledTimes(2)
  })

  it('closes the window of an authority a bulk deletion removed, never saying the load failed (#486)', async () => {
    m.cas.mockResolvedValueOnce({ data: NEW }).mockResolvedValue({ data: OLD })
    const onClose = vi.fn()
    render(<CAFloat ids={['7']} idPrefix="t" onClose={onClose} />)
    await screen.findByText('side 7')
    act(() => { window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'ca', action: 'delete', ids: [7] } })) })
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
    expect(m.said).not.toContain('inspector.loadFailed')
  })

  it('stays open when the deletion took other authorities', async () => {
    m.cas.mockResolvedValue({ data: NEW })
    const onClose = vi.fn()
    render(<CAFloat ids={['7']} idPrefix="t" onClose={onClose} />)
    await screen.findByText('side 7')
    act(() => { window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'ca', action: 'delete', ids: [3] } })) })
    await waitFor(() => expect(m.cas).toHaveBeenCalledTimes(2))
    expect(onClose).not.toHaveBeenCalled()
    expect(screen.getByText('side 7')).toBeTruthy()
  })
})
