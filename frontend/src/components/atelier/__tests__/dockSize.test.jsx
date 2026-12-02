/**
 * The size button of the bottom dock against the room its page's list leaves (listRoom): disabled
 * under one step of play, else every press moves the dock by at least one step.
 */
import { useState } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

const room = vi.hoisted(() => ({ value: Infinity }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k) => k, i18n: { language: 'fr' } }),
}))
vi.mock('../../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))
vi.mock('../helpers', async (orig) => ({ ...(await orig()), listRoom: () => room.value }))

import { Dock } from '../Dock'
import { DOCK_DEFAULTS, DockPreferenceContext } from '../dockSide'

const writes = []
function Held({ children, height }) {
  const [pref, setPref] = useState(height ? { ...DOCK_DEFAULTS, height } : DOCK_DEFAULTS)
  const [collapsed, setCollapsed] = useState(false)
  const setGeometry = (patch) => { writes.push(patch); setPref((cur) => ({ ...cur, ...patch })) }
  return <DockPreferenceContext.Provider value={{ ...pref, setGeometry, collapsed, setCollapsed }}>{children}</DockPreferenceContext.Provider>
}
const mount = (height) => render(
  <Held height={height}><Dock label="Inspecteur" tabsLabel="Ouverts" tabs={[{ key: 1, title: 'vpn', icon: 'cert' }]} activeKey={1} onClose={() => {}}><p>corps</p></Dock></Held>,
)
const sizeButton = () => document.querySelector('[data-action="dock-size"]')
const now = () => Number(screen.getByRole('separator').getAttribute('aria-valuenow'))

beforeEach(() => {
  writes.length = 0
  window.innerWidth = 1600
  window.innerHeight = 1000
})

describe('the size button of the bottom dock', () => {
  it('is disabled with no room to move, and writes nothing', () => {
    room.value = 200
    mount()
    expect(sizeButton()).toBeDisabled()
    fireEvent.click(sizeButton())
    expect(writes).toEqual([])
  })

  it('reduces to 210 and grows back to 250 when the list leaves 250 px', () => {
    room.value = 250
    mount()
    expect(sizeButton()).toBeEnabled()
    fireEvent.click(sizeButton())
    expect(writes.at(-1)).toEqual({ height: 210 })
    fireEvent.click(sizeButton())
    expect(writes.at(-1)).toEqual({ height: 250 })
  })

  it.each([211, 229, 230, 279, 297, 298])('is disabled or moves by at least one step with %i px of room', (value) => {
    room.value = value
    mount()
    if (sizeButton().disabled) {
      expect(value - 210).toBeLessThan(20)
      return
    }
    for (let i = 0; i < 4; i += 1) {
      const before = now()
      fireEvent.click(sizeButton())
      expect(Math.abs(now() - before)).toBeGreaterThanOrEqual(20)
    }
  })

  // A drag can leave the dock between its ends: the button then moves a full step or is off
  it.each([[235, 222], [235, 223], [239, 224], [245, 227], [250, 230]])('with %i px of room and %i px saved, a press moves a full step or the button is off', (value, saved) => {
    room.value = value
    mount(saved)
    if (sizeButton().disabled) return
    const before = now()
    fireEvent.click(sizeButton())
    expect(Math.abs(now() - before)).toBeGreaterThanOrEqual(20)
  })

  it('names the 211 px case disabled', () => {
    room.value = 211
    mount()
    expect(sizeButton()).toBeDisabled()
  })
})
