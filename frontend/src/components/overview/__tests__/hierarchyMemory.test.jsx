/**
 * The hierarchy card keeps the parts it got when one is refused: opened on the tab's memory, a
 * refusal of the authorities takes the remembered ones back while the issuances still show.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, act, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const api = vi.hoisted(() => ({ getAll: vi.fn(), getIssuance: vi.fn(), peekAll: vi.fn(), peekIssuance: vi.fn() }))
vi.mock('react-i18next', () => ({
  Trans: ({ i18nKey }) => i18nKey,
  useTranslation: () => ({ t: (key) => key }),
}))
vi.mock('../../../services', () => ({
  casService: { getAll: api.getAll, peekAll: api.peekAll },
  overviewService: { getIssuance: api.getIssuance, peekIssuance: api.peekIssuance },
}))
vi.mock('../../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ connectionState: 'connected' }),
  ConnectionState: { CONNECTED: 'connected', DISCONNECTED: 'disconnected', CONNECTING: 'connecting', ERROR: 'error' },
}))
vi.mock('../../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: () => true }) }))

import { HierarchyCard } from '..'

function hold() {
  let fail
  const promise = new Promise((_, reject) => { fail = reject })
  return { promise, fail }
}

describe('the hierarchy card and the read memory', () => {
  it('shows the remembered authorities at once, and a refusal of them takes them back', async () => {
    const issuance = { data: { by_ca: [{ caref: 'r1', issued: 2, total: 2 }] } }
    api.peekAll.mockReturnValue({ data: [{ id: 1, refid: 'r1', descr: 'Remembered Root' }], meta: { total: 1 } })
    api.peekIssuance.mockReturnValue(issuance)
    const refused = hold()
    api.getAll.mockReturnValue(refused.promise)
    api.getIssuance.mockResolvedValue(issuance)
    render(<MemoryRouter><HierarchyCard /></MemoryRouter>)
    expect(screen.getByText('Remembered Root')).toBeInTheDocument()
    await waitFor(() => expect(api.getAll).toHaveBeenCalledTimes(1))
    expect(screen.getByText('Remembered Root')).toBeInTheDocument()
    await act(async () => { refused.fail(Object.assign(new Error('no'), { status: 403 })) })
    expect(screen.queryByText('Remembered Root')).toBeNull()
    expect(document.querySelector('#card-hierarchy')).not.toBeNull()
  })
})
