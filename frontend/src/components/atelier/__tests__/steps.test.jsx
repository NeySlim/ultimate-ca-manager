/**
 * The step bar of a dialog in steps (the mockup's `.steps`): an ordered list, the current step
 * marked aria-current="step", the steps done ticked and reachable, the steps ahead not.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k) => k, i18n: { language: 'en' } }),
}))

import { Steps } from '../Steps'
import { Steps as Exported } from '..'

const STEPS = [{ id: 'dns', label: 'DNS' }, { id: 'domains', label: 'Domains' }, { id: 'account', label: 'Account' }, { id: 'clients', label: 'Clients' }]

describe('Steps', () => {
  it('draws the four steps in an ordered list, the current one marked', () => {
    render(<Steps steps={STEPS} current={2} onGo={() => {}} label="Progress" />)
    const list = screen.getByRole('list', { name: 'Progress' })
    expect(list.tagName).toBe('OL')
    expect(list).toHaveClass('steps')
    const items = within(list).getAllByRole('listitem')
    expect(items).toHaveLength(4)
    expect(items.map((li) => li.getAttribute('aria-current'))).toEqual([null, null, 'step', null])
    expect(items[2]).toHaveClass('step', 'active')
    expect(items.map((li) => li.textContent)).toEqual(['DNS atelier.stepDone', 'Domains atelier.stepDone', '3Account', '4Clients'])
  })

  it('makes the steps done buttons that go back, the steps ahead plain text', () => {
    const onGo = vi.fn()
    render(<Steps steps={STEPS} current={2} onGo={onGo} label="Progress" />)
    const buttons = screen.getAllByRole('button')
    expect(buttons).toHaveLength(2)
    fireEvent.click(screen.getByRole('button', { name: /Domains/ }))
    expect(onGo).toHaveBeenCalledWith(1)
    fireEvent.click(screen.getByRole('button', { name: /DNS/ }))
    expect(onGo).toHaveBeenLastCalledWith(0)
    // The current step and the steps ahead are not clickable
    expect(screen.queryByRole('button', { name: /Account/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Clients/ })).toBeNull()
  })

  it('ticks a step done, in words for a screen reader', () => {
    const { container } = render(<Steps steps={STEPS} current={1} onGo={() => {}} label="Progress" />)
    const done = screen.getByRole('button', { name: /DNS/ })
    expect(done).toHaveAccessibleName(/^DNS\s*atelier\.stepDone$/)
    expect(done.querySelector('svg.icon')).not.toBeNull()
    expect(container.querySelectorAll('.sr-only')).toHaveLength(1)
  })

  it('without onGo, a step done is ticked but not a button', () => {
    render(<Steps steps={STEPS.slice(0, 2)} current={1} label="Progress" />)
    expect(screen.queryAllByRole('button')).toHaveLength(0)
    expect(screen.getAllByRole('listitem')[0].querySelector('svg.icon')).not.toBeNull()
  })

  it('is exported with the other gabarits', () => {
    expect(Exported).toBe(Steps)
  })
})
