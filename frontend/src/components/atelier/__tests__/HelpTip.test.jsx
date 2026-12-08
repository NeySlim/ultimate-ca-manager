/**
 * The « ? » beside a label: a long hint waits in a bubble opened by hover, focus or click (a click
 * pins it; a second click, Escape or a click elsewhere closes it), its text kept in the DOM so the
 * field's aria-describedby still reads it. A short hint stays under the field, as before.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import { HelpTip } from '../HelpTip'
import { isShortHint, hintAsTip } from '../hintRule'
import { Input, Select, Textarea, ToggleSwitch, ChoiceField, RadioOption } from '../Form'
import { DurationField } from '../DurationField'
import { SettingsField, SettingsGroup, SettingsTest, SettingsFrame } from '../SettingsView'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k, o) => (o?.label ? `${k}:${o.label}` : k) }) }))

const LONG = 'Force these organisational fields on every certificate issued from this template. The request cannot change them.'
const SHORT = 'For example 443'

const openOf = (btn) => btn.getAttribute('aria-expanded') === 'true'

describe('HelpTip', () => {
  const draw = () => render(<div><HelpTip id="hint-x" label="Port">{LONG}</HelpTip><button type="button">elsewhere</button></div>)

  it('names its button after the label and keeps the text in the DOM while closed', () => {
    draw()
    const btn = screen.getByRole('button', { name: 'common.helpFor:Port' })
    expect(openOf(btn)).toBe(false)
    expect(document.getElementById('hint-x')).toHaveTextContent(LONG)
  })

  it('opens on hover and closes when the pointer leaves', () => {
    draw()
    const btn = screen.getByRole('button', { name: 'common.helpFor:Port' })
    fireEvent.mouseEnter(btn.parentElement)
    expect(openOf(btn)).toBe(true)
    expect(document.getElementById('hint-x')).toHaveClass('open')
    fireEvent.mouseLeave(btn.parentElement)
    expect(openOf(btn)).toBe(false)
  })

  it('opens on keyboard focus and closes on blur', () => {
    draw()
    const btn = screen.getByRole('button', { name: 'common.helpFor:Port' })
    fireEvent.focus(btn)
    expect(openOf(btn)).toBe(true)
    fireEvent.blur(btn)
    expect(openOf(btn)).toBe(false)
  })

  it('a click pins it past the pointer leaving; a second click closes it', () => {
    draw()
    const btn = screen.getByRole('button', { name: 'common.helpFor:Port' })
    fireEvent.click(btn)
    fireEvent.mouseLeave(btn.parentElement)
    expect(openOf(btn)).toBe(true)
    fireEvent.click(btn)
    expect(openOf(btn)).toBe(false)
  })

  it('Escape closes it and does not reach the dialog around it', () => {
    const outer = vi.fn()
    render(<div onKeyDown={(e) => { if (!e.defaultPrevented) outer() }}><HelpTip id="hint-e" label="Port">{LONG}</HelpTip></div>)
    const btn = screen.getByRole('button', { name: 'common.helpFor:Port' })
    fireEvent.click(btn)
    fireEvent.keyDown(btn, { key: 'Escape' })
    expect(openOf(btn)).toBe(false)
    expect(outer).not.toHaveBeenCalled()
    // closed, Escape is the dialog's again
    fireEvent.keyDown(btn, { key: 'Escape' })
    expect(outer).toHaveBeenCalledTimes(1)
  })

  it('opens in the top layer, out of any panel or dialog that would clip it, and leaves it on close', () => {
    const show = vi.fn()
    const hide = vi.fn()
    Object.assign(HTMLElement.prototype, { showPopover: show, hidePopover: hide })
    try {
      render(<HelpTip id="t1" label="Port">{LONG}</HelpTip>)
      const text = document.getElementById('t1')
      expect(text).toHaveAttribute('popover', 'manual')
      fireEvent.click(screen.getByRole('button'))
      expect(show.mock.contexts).toEqual([text])
      fireEvent.click(screen.getByRole('button'))
      expect(hide.mock.contexts).toEqual([text])
    } finally {
      delete HTMLElement.prototype.showPopover
      delete HTMLElement.prototype.hidePopover
    }
  })

  it('stays as narrow as its dialog and as low as the side it opens on, scrolling beyond', () => {
    const rect = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height, x: left, y: top })
    render(<dialog open><HelpTip id="t2" label="Port">{LONG}</HelpTip></dialog>)
    const dialog = document.querySelector('dialog')
    const btn = screen.getByRole('button')
    const text = document.getElementById('t2')
    dialog.getBoundingClientRect = () => rect(16, 40, 328, 600)
    btn.getBoundingClientRect = () => rect(300, 400, 16, 16)
    text.getBoundingClientRect = () => rect(0, 0, 312, 900)
    fireEvent.click(btn)
    expect(text.style.getPropertyValue('--help-tip-room')).toBe('312px')
    // 400 - 40 - 6 above it, 640 - 416 - 6 below: it opens above, as high as that room less the edge
    expect(text.dataset.side).toBe('top')
    expect(text.style.maxHeight).toBe('346px')
    expect(text.style.overflowY).toBe('auto')
    expect(Number.parseFloat(text.style.left) + 312).toBeLessThanOrEqual(344 - 8)
  })

  describe('in a window of 1250 by 900', () => {
    const rect = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height, x: left, y: top })
    const size = { w: window.innerWidth, h: window.innerHeight }
    beforeEach(() => { Object.assign(window, { innerWidth: 1250, innerHeight: 900 }) })
    afterEach(() => { Object.assign(window, { innerWidth: size.w, innerHeight: size.h }) })
    // The bubble as drawn: left and top as place() sets them, its height capped by maxHeight
    const drawn = (text, h) => {
      const top = Number.parseFloat(text.style.top)
      const height = text.style.maxHeight ? Math.min(h, Number.parseFloat(text.style.maxHeight)) : h
      return { top, bottom: top + height }
    }
    const setup = (btnTop) => {
      render(<HelpTip id="t3" label="Port">{LONG}</HelpTip>)
      const btn = screen.getByRole('button')
      const text = document.getElementById('t3')
      let at = btnTop
      btn.getBoundingClientRect = () => rect(400, at, 16, 16)
      text.getBoundingClientRect = () => rect(0, 0, 322, 116)
      return { btn, text, move: (top) => { at = top } }
    }

    it('stays in the window when its button lies below it', () => {
      const { btn, text } = setup(1054)
      fireEvent.focus(btn)
      const { top, bottom } = drawn(text, 116)
      expect(top).toBeGreaterThanOrEqual(8)
      expect(bottom).toBeLessThanOrEqual(900 - 8)
    })

    it('stays in the window when a scroll takes its button out of it', () => {
      const { btn, text, move } = setup(400)
      fireEvent.focus(btn)
      expect(drawn(text, 116).top).toBe(422)
      move(1054)
      fireEvent.scroll(window)
      const { top, bottom } = drawn(text, 116)
      expect(top).toBeGreaterThanOrEqual(8)
      expect(bottom).toBeLessThanOrEqual(900 - 8)
      move(-200)
      fireEvent.scroll(window)
      expect(drawn(text, 116).top).toBeGreaterThanOrEqual(8)
    })

    it('a bubble taller than the window stays within it, its button below or above it', () => {
      for (const btnTop of [2000, -1500]) {
        cleanup()
        const { btn, text } = setup(btnTop)
        text.getBoundingClientRect = () => rect(0, 0, 322, 1000)
        fireEvent.focus(btn)
        const { top, bottom } = drawn(text, 1000)
        expect(top).toBeGreaterThanOrEqual(8)
        expect(bottom).toBeLessThanOrEqual(900 - 8)
      }
    })

    it('follows its button when content above moves it without a scroll', () => {
      const frames = []
      const raf = vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => frames.push(cb))
      const caf = vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {})
      try {
        const { btn, text, move } = setup(400)
        fireEvent.focus(btn)
        expect(drawn(text, 116).top).toBe(422)
        move(300)
        frames.splice(0).forEach((cb) => cb(0))
        expect(drawn(text, 116).top).toBe(322)
      } finally {
        raf.mockRestore()
        caf.mockRestore()
      }
    })
  })

  it('a click elsewhere closes a pinned bubble', () => {
    draw()
    const btn = screen.getByRole('button', { name: 'common.helpFor:Port' })
    fireEvent.click(btn)
    fireEvent.pointerDown(screen.getByRole('button', { name: 'elsewhere' }))
    expect(openOf(btn)).toBe(false)
  })
})

describe('the short or long rule', () => {
  it('keeps one line of at most two sentences inline and sends a longer hint to the bubble', () => {
    expect(isShortHint(SHORT)).toBe(true)
    expect(isShortHint('Separate several addresses with commas.')).toBe(true)
    expect(isShortHint(LONG)).toBe(false)
    expect(isShortHint('Two words. Then more.')).toBe(true)
    expect(isShortHint('The outcome shows here; nothing is saved.')).toBe(true)
    expect(isShortHint('One. Two. Three.')).toBe(false)
    expect(isShortHint('x'.repeat(80))).toBe(true)
    expect(isShortHint('x'.repeat(81))).toBe(false)
    // a wide script takes two columns a character
    expect(isShortHint('证'.repeat(40))).toBe(true)
    expect(isShortHint('证'.repeat(41))).toBe(false)
    expect(isShortHint('一句话。再一句')).toBe(true)
    expect(isShortHint('一句。两句。三句')).toBe(false)
  })

  it('obeys a forced mode, and keeps a hint that is not text inline', () => {
    expect(hintAsTip(LONG, 'inline')).toBe(false)
    expect(hintAsTip(SHORT, 'tip')).toBe(true)
    expect(hintAsTip(<b>{LONG}</b>)).toBe(false)
    expect(hintAsTip(undefined, 'tip')).toBe(false)
  })
})

const tipOf = (name) => screen.queryByRole('button', { name: `common.helpFor:${name}` })

describe('fields with a hint', () => {
  it('a short hint stays under the input, a long one goes to the bubble the input still names', () => {
    const { container, rerender } = render(<Input id="p" label="Port" hint={SHORT} value="" onChange={() => {}} />)
    expect(tipOf('Port')).toBeNull()
    expect(container.querySelector('.field > small#hint-p')).toHaveTextContent(SHORT)
    rerender(<Input id="p" label="Port" hint={LONG} value="" onChange={() => {}} />)
    expect(tipOf('Port')).not.toBeNull()
    expect(container.querySelector('.field > small')).toBeNull()
    const box = screen.getByLabelText('Port')
    expect(document.getElementById(box.getAttribute('aria-describedby'))).toHaveTextContent(LONG)
  })

  it('hintMode forces the place either way', () => {
    const { container, rerender } = render(<Input id="p" label="Port" hint={LONG} hintMode="inline" value="" onChange={() => {}} />)
    expect(tipOf('Port')).toBeNull()
    expect(container.querySelector('.field > small#hint-p')).toHaveTextContent(LONG)
    expect(container.querySelector('input')).not.toHaveAttribute('hintmode')
    rerender(<Input id="p" label="Port" hint={SHORT} hintMode="tip" value="" onChange={() => {}} />)
    expect(tipOf('Port')).not.toBeNull()
  })

  it('a select and a textarea follow the same rule', () => {
    render(<><Select id="s" label="Mode" hint={LONG} options={[{ value: 'a', label: 'A' }]} value="a" /><Textarea id="t" label="Note" hint={LONG} /></>)
    for (const [name, id] of [['Mode', 's'], ['Note', 't']]) {
      expect(tipOf(name)).not.toBeNull()
      expect(screen.getByLabelText(name)).toHaveAttribute('aria-describedby', `hint-${id}`)
      expect(document.getElementById(`hint-${id}`)).toHaveTextContent(LONG)
    }
  })

  it('a check line with a long description puts it in the bubble beside the line; the box still names it', () => {
    render(<ToggleSwitch id="c" label="Auto-enrolment" description={LONG} checked={false} onChange={() => {}} />)
    const box = screen.getByRole('checkbox', { name: 'Auto-enrolment' })
    expect(tipOf('Auto-enrolment')).not.toBeNull()
    expect(document.getElementById(box.getAttribute('aria-describedby'))).toHaveTextContent(LONG)
  })

  it('a radio choice with a long hint keeps its name and reads the hint as its description', () => {
    render(<ChoiceField name="k" legend="Key" value="a" options={[{ value: 'a', label: 'Here', hint: LONG }, { value: 'b', label: 'There', hint: SHORT }]} />)
    const here = screen.getByRole('radio', { name: 'Here' })
    expect(tipOf('Here')).not.toBeNull()
    expect(document.getElementById(here.getAttribute('aria-describedby'))).toHaveTextContent(LONG)
    expect(tipOf('There')).toBeNull()
    expect(screen.getByText(SHORT).tagName).toBe('SMALL')
  })

  it('a click in the open bubble of a radio reads it, never picks the radio', () => {
    const onPick = vi.fn()
    render(<RadioOption id="r1" name="k" option={{ value: 'a', label: 'Here', hint: LONG }} checked={false} onPick={onPick} />)
    fireEvent.click(tipOf('Here'))
    expect(onPick).not.toHaveBeenCalled()
    fireEvent.click(document.getElementById('r1-hint'))
    expect(onPick).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('Here'))
    expect(onPick).toHaveBeenCalledTimes(1)
  })

  it('a duration keeps its reminder visible and its long hint in the bubble', () => {
    render(<DurationField id="d" label="Validity" hint={LONG} value={{ amount: '30', unit: 'days' }} onChange={() => {}} />)
    expect(tipOf('Validity')).not.toBeNull()
    expect(screen.getByTestId('validity-hint')).toBeInTheDocument()
    expect(screen.getByLabelText('Validity').getAttribute('aria-describedby').split(' ')).toContain('hint-d')
  })
})

describe('settings', () => {
  it('a setting with a long hint gets its bubble; a short one stays under it', () => {
    const { container } = render(<>
      <SettingsField field={{ key: 'a', label: 'Alpha', hint: LONG }} value="" onChange={() => {}} />
      <SettingsField field={{ key: 'b', label: 'Beta', hint: SHORT }} value="" onChange={() => {}} />
      <SettingsField field={{ key: 'c', label: 'Gamma', hint: LONG, checkbox: true }} value={false} onChange={() => {}} />
    </>)
    expect(tipOf('Alpha')).not.toBeNull()
    expect(screen.getByLabelText('Alpha')).toHaveAttribute('aria-describedby', 'hint-set-a')
    expect(document.getElementById('hint-set-a')).toHaveTextContent(LONG)
    expect(tipOf('Beta')).toBeNull()
    expect(container.querySelector('small#hint-set-b')).toHaveTextContent(SHORT)
    expect(tipOf('Gamma')).not.toBeNull()
    expect(document.getElementById(screen.getByRole('checkbox', { name: 'Gamma' }).getAttribute('aria-describedby'))).toHaveTextContent(LONG)
  })

  it('a group with a long hint puts it beside its legend, the group keeps its name', () => {
    const { container } = render(<SettingsGroup legend="Ports" hint={LONG}><span /></SettingsGroup>)
    expect(container.querySelector('.group-hint')).toBeNull()
    expect(tipOf('Ports')).not.toBeNull()
    const group = screen.getByRole('group', { name: 'Ports' })
    expect(document.getElementById(group.getAttribute('aria-describedby'))).toHaveTextContent(LONG)
  })

  it('a section with a long description puts it beside its title; a short one stays under it', () => {
    const { container, rerender } = render(<SettingsFrame id="w" label="Windows" desc={LONG}><span /></SettingsFrame>)
    expect(tipOf('Windows')).not.toBeNull()
    expect(container.querySelector('.panel-heading p')).toBeNull()
    expect(document.getElementById(container.querySelector('section').getAttribute('aria-describedby'))).toHaveTextContent(LONG)
    rerender(<SettingsFrame id="w" label="Windows" desc={SHORT}><span /></SettingsFrame>)
    expect(tipOf('Windows')).toBeNull()
    expect(container.querySelector('.panel-heading p')).toHaveTextContent(SHORT)
  })

  it('a test with a long hint at rest shows it in a bubble beside its button', () => {
    const { container } = render(<SettingsTest id="smtp" label="Send a test" hint={LONG} onTest={() => {}} result={null} />)
    expect(tipOf('Send a test')).not.toBeNull()
    expect(container.querySelector('.test-result')).toBeNull()
  })
})
