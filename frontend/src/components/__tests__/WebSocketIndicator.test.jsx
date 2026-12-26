/** The live connection in the foot of the menu: silent until it is lost, then a button that reconnects. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

const ws = vi.hoisted(() => ({ state: 'connected', connect: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
vi.mock('../../hooks/useWebSocket', () => ({
  ConnectionState: { CONNECTING: 'connecting', CONNECTED: 'connected', DISCONNECTED: 'disconnected', ERROR: 'error' },
  useWebSocket: () => ({ connectionState: ws.state, isConnected: ws.state === 'connected', connect: ws.connect }),
}))

import { WebSocketIndicator } from '../WebSocketIndicator'

describe('WebSocketIndicator', () => {
  beforeEach(() => { ws.connect.mockReset() })

  it.each(['connected', 'connecting', 'disconnected'])('draws nothing while %s', (state) => {
    ws.state = state
    const { container } = render(<WebSocketIndicator />)
    expect(container).toBeEmptyDOMElement()
  })

  it('names the loss and reconnects on a click', () => {
    ws.state = 'error'
    render(<WebSocketIndicator />)
    const button = screen.getByRole('button', { name: 'websocket.status.error' })
    expect(button).toHaveAttribute('title', 'websocket.status.error')
    fireEvent.click(button)
    expect(ws.connect).toHaveBeenCalledTimes(1)
  })
})
