/**
 * A dashboard card opens on what the tab last read for it, then reads again: the answer replaces
 * the figures in place (nothing remounts, the scroll stays), a refusal shows the card's own state.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, act } from '@testing-library/react'
import { useCardData } from '../shared'
import { REFRESH_EVENT } from '../../../lib/overviewRefresh'

vi.mock('../../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: () => true }) }))
vi.mock('../../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ connectionState: 'connected' }),
  ConnectionState: { CONNECTED: 'connected', DISCONNECTED: 'disconnected', CONNECTING: 'connecting', ERROR: 'error' },
}))

function Probe({ fetcher, peek }) {
  const state = useCardData(fetcher, ['certificate'], null, peek)
  if (state.status === 'loading') return <p>skeleton</p>
  if (state.status !== 'ready') return <p>{state.status}</p>
  return <div data-testid="body" style={{ overflow: 'auto' }}>{(state.data?.rows || []).join(',')}</div>
}

function hold() {
  let settle
  let fail
  const promise = new Promise((resolve, reject) => { settle = resolve; fail = reject })
  return { promise, settle, fail }
}

describe('a card and the read memory', () => {
  it('shows the remembered figures at once, still reads, and replaces them in place', async () => {
    const answer = hold()
    const fetcher = vi.fn(() => answer.promise)
    render(<Probe fetcher={fetcher} peek={() => ({ data: { rows: ['old'] } })} />)
    const body = screen.getByTestId('body')
    expect(body).toHaveTextContent('old')
    expect(fetcher).toHaveBeenCalledTimes(1)
    body.scrollTop = 40
    await act(async () => { answer.settle({ data: { rows: ['new'] } }) })
    expect(screen.getByTestId('body')).toBe(body)
    expect(body).toHaveTextContent('new')
    expect(body.scrollTop).toBe(40)
  })

  it('a refused read shows « forbidden », not the remembered figures', async () => {
    const answer = hold()
    render(<Probe fetcher={() => answer.promise} peek={() => ({ data: { rows: ['old'] } })} />)
    expect(screen.getByTestId('body')).toHaveTextContent('old')
    await act(async () => { answer.fail(Object.assign(new Error('no'), { status: 403 })) })
    expect(screen.queryByTestId('body')).toBeNull()
    expect(screen.getByText('forbidden')).toBeInTheDocument()
  })

  it('another failure shows the error, not the remembered figures', async () => {
    const answer = hold()
    render(<Probe fetcher={() => answer.promise} peek={() => ({ data: { rows: ['old'] } })} />)
    await act(async () => { answer.fail(Object.assign(new Error('down'), { status: 500 })) })
    expect(screen.getByText('error')).toBeInTheDocument()
  })

  it('a background reload that fails while the remembered figures show takes them back', async () => {
    const first = hold()
    const second = hold()
    const fetcher = vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    render(<Probe fetcher={fetcher} peek={() => ({ data: { rows: ['old'] } })} />)
    act(() => { window.dispatchEvent(new Event(REFRESH_EVENT)) })
    expect(fetcher).toHaveBeenCalledTimes(2)
    await act(async () => { second.fail(Object.assign(new Error('down'), { status: 500 })) })
    expect(screen.queryByTestId('body')).toBeNull()
    expect(screen.getByText('error')).toBeInTheDocument()
  })

  it('without memory the card opens on its skeleton', () => {
    render(<Probe fetcher={() => new Promise(() => {})} peek={() => undefined} />)
    expect(screen.getByText('skeleton')).toBeInTheDocument()
  })
})
