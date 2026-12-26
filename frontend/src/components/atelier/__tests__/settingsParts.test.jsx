/**
 * The pieces a settings page composes (settingsView() split): a column that is not a form when the
 * sections hold their own, a frame drawn under the mockup rules, a
 * group with its sentence, a test with its outcome announced, a save bar outside any form, a table
 * of contents that links to a page address, and the quiet focus of a link landing.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, act, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k) }),
}))

import { SettingsLayout, SettingsFrame, SettingsGroup, SettingsTest, SettingsSaveBar, SettingsToc, SettingsJump } from '../SettingsView'
import { jumpTo } from '../helpers'

describe('settings layout', () => {
  it('holds the sections in a div when they bring forms of their own, a form otherwise', () => {
    const { rerender } = render(<SettingsLayout toc={<nav />}><form data-testid="own"><input aria-label="x" /></form></SettingsLayout>)
    expect(document.getElementById('settings-form').tagName).toBe('DIV')
    expect(screen.getByTestId('own').parentElement).toBe(document.getElementById('settings-form'))
    const onSubmit = vi.fn()
    rerender(<SettingsLayout toc={<nav />} onSubmit={onSubmit}><input aria-label="y" /></SettingsLayout>)
    expect(document.getElementById('settings-form').tagName).toBe('FORM')
    fireEvent.submit(document.getElementById('settings-form'))
    expect(onSubmit).toHaveBeenCalledTimes(1)
  })

  it('puts the history after the column, inside the main part', () => {
    render(<SettingsLayout toc={<nav />} history={<section data-testid="history" />}><p>x</p></SettingsLayout>)
    const main = document.querySelector('.settings-main')
    expect(main.lastElementChild).toBe(screen.getByTestId('history'))
    expect(main.firstElementChild).toBe(document.getElementById('settings-form'))
  })
})

describe('settings frame and group', () => {
  it('draws a section body under the mockup rules, its state and refusal in the heading', () => {
    render(<SettingsFrame id="general" label="Général" desc="Identité." aside={<span data-testid="aside" />} error="Refusé"><p>new</p></SettingsFrame>)
    expect(screen.getByText('new').parentElement).toHaveClass('settings-body')
    const general = document.getElementById('set-sec-general')
    expect(general).toHaveAttribute('aria-labelledby', 'set-title-general')
    expect(general.querySelector('.panel-heading')).toContainElement(screen.getByTestId('aside'))
    expect(screen.getByRole('alert')).toHaveTextContent('Refusé')
  })

  it('draws a group with its legend, its sentence, a grid of fields or a stack of blocks', () => {
    const { container } = render(<>
      <SettingsGroup legend="Instance" hint="Ce que fait le groupe."><div className="field" /></SettingsGroup>
      <SettingsGroup legend="État" grid={false}><dl /></SettingsGroup>
    </>)
    const [fields, blocks] = container.querySelectorAll('fieldset.settings-group')
    expect(fields.querySelector('legend')).toHaveTextContent('Instance')
    expect(fields.querySelector('.group-hint')).toHaveTextContent('Ce que fait le groupe.')
    expect(fields.querySelector('.settings-grid > .field')).not.toBeNull()
    expect(blocks.querySelector('.settings-stack > dl')).not.toBeNull()
    expect(blocks.querySelector('.group-hint')).toBeNull()
  })

  it('marks the group that keeps the whole card', () => {
    const { container } = render(
      <SettingsFrame id="s" label="Planificateur">
        <SettingsGroup legend="Champs"><div className="field" /></SettingsGroup>
        <SettingsGroup legend="Tâches" grid={false} wide><table /></SettingsGroup>
      </SettingsFrame>,
    )
    const [fields, table] = container.querySelectorAll('fieldset.settings-group')
    expect(fields).not.toHaveClass('wide')
    expect(table).toHaveClass('wide')
  })
})

describe('settings test', () => {
  it('shows the hint at rest, then the outcome announced in its tone', () => {
    const onTest = vi.fn()
    const { rerender } = render(<SettingsTest id="email" label="Tester" hint="Avec les valeurs enregistrées." onTest={onTest} />)
    expect(document.getElementById('test-result-email')).toHaveClass('test-result', 'muted')
    fireEvent.click(screen.getByRole('button', { name: 'Tester' }))
    expect(onTest).toHaveBeenCalled()
    rerender(<SettingsTest id="email" label="Tester" busy onTest={onTest} result={{ ok: true, text: 'Envoyé.' }} />)
    expect(screen.getByRole('button', { name: 'Tester' })).toBeDisabled()
    expect(screen.getByRole('status')).toHaveTextContent('Envoyé.')
    expect(screen.getByRole('status')).toHaveClass('good')
  })
})

describe('settings save bar', () => {
  it('saves by its button outside any form, and names the pending fields or counts them', () => {
    const onSave = vi.fn()
    const onReset = vi.fn()
    const { rerender } = render(<SettingsSaveBar dirty pending={['Port']} onSave={onSave} onReset={onReset} announce="Enregistré." />)
    expect(screen.getByRole('button', { name: 'common.save' })).toHaveAttribute('type', 'button')
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    fireEvent.click(screen.getByRole('button', { name: 'sectioned.undo' }))
    expect(onSave).toHaveBeenCalledTimes(1)
    expect(onReset).toHaveBeenCalledTimes(1)
    expect(document.getElementById('settings-state')).toHaveTextContent('sectioned.pendingFields {"fields":"Port"}')
    expect(document.getElementById('settings-savebar')).toHaveClass('dirty')
    expect(document.getElementById('settings-announce')).toHaveTextContent('Enregistré.')
    rerender(<SettingsSaveBar dirty count={3} sections={['SMTP']} onSave={onSave} />)
    expect(document.getElementById('settings-state')).toHaveTextContent('sectioned.pendingCount {"count":3,"sections":"SMTP"}')
    rerender(<SettingsSaveBar dirty={false} lastSaved={{ at: '6 nov.' }} onSave={onSave} />)
    expect(screen.getByRole('button', { name: 'common.save' })).toBeDisabled()
    expect(document.getElementById('settings-state')).toHaveTextContent('sectioned.lastSaved {"date":"6 nov."}')
  })
})

describe('settings save bar in the page head', () => {
  it('gives its whole state as the title, the text shown being cut to two lines', () => {
    const { rerender } = render(<SettingsSaveBar head dirty pending={['Port', 'Hôte']} onSave={() => {}} />)
    const state = document.getElementById('settings-state')
    expect(state).toHaveAttribute('title', 'sectioned.pendingTitlesectioned.pendingFields {"fields":"Port, Hôte"}')
    expect(state.querySelector('.settings-state-text')).toHaveTextContent('sectioned.pendingFields {"fields":"Port, Hôte"}')
    expect(document.getElementById('settings-savebar')).toHaveClass('settings-savebar', 'dirty')
    rerender(<SettingsSaveBar head failed={['SMTP']} onSave={() => {}} />)
    expect(state).toHaveAttribute('title', 'sectioned.saveFailedTitlesectioned.saveFailedIn {"sections":"SMTP"}')
    rerender(<SettingsSaveBar head dirty={false} lastSaved={{ at: '6 nov.', by: 'admin' }} onSave={() => {}} />)
    expect(state).toHaveAttribute('title', 'sectioned.nothingPending sectioned.lastSavedBy {"date":"6 nov.","user":"admin"}')
  })
})

describe('settings table of contents', () => {
  const sections = [{ id: 'general', label: 'Général', icon: 'settings' }, { id: 'email', label: 'SMTP', icon: 'send' }]
  it('links each entry to the address the page gives, the mockup anchor otherwise', () => {
    const { rerender } = render(<SettingsToc sections={sections} label="Sections" />)
    expect(screen.getByRole('link', { name: /SMTP/ })).toHaveAttribute('href', '#set-sec-email')
    rerender(<SettingsToc sections={sections} label="Sections" current="email" hrefFor={(id) => `/settings?tab=${id}`} />)
    expect(screen.getByRole('link', { name: /SMTP/ })).toHaveAttribute('href', '/settings?tab=email')
    expect(screen.getByRole('link', { name: /SMTP/ })).toHaveAttribute('aria-current', 'true')
  })

  it('jumps from the phone select and tells the page', () => {
    const onJump = vi.fn()
    render(<><SettingsJump sections={sections} onJump={onJump} /><SettingsFrame id="email" label="SMTP"><p>x</p></SettingsFrame></>)
    fireEvent.change(screen.getByLabelText('sectioned.jumpLabel'), { target: { value: 'email' } })
    expect(document.activeElement).toBe(document.getElementById('set-title-email'))
    expect(onJump).toHaveBeenCalledWith('email')
  })
})

describe('settings table of contents in groups', () => {
  const grouped = [
    { id: 'general', label: 'General', icon: 'settings', group: 'Instance' }, { id: 'https', label: 'HTTPS', icon: 'cert', group: 'Instance' },
    { id: 'sso', label: 'SSO', icon: 'users', group: 'Security' }, { id: 'about', label: 'About', icon: 'help' },
  ]

  it('titles each group over its links, a section of no group alone after them', () => {
    render(<SettingsToc sections={grouped} label="Sections" current="https" />)
    const toc = screen.getByRole('navigation', { name: 'Sections' })
    expect(within(toc).getAllByRole('heading').map((h) => h.textContent)).toEqual(['Instance', 'Security'])
    const listed = (name) => within(within(toc).getByRole('list', { name })).getAllByRole('link').map((a) => a.textContent)
    expect(listed('Instance')).toEqual(['General', 'HTTPS'])
    expect(listed('Security')).toEqual(['SSO'])
    const lists = within(toc).getAllByRole('list')
    expect(lists).toHaveLength(3)
    expect(lists[2]).not.toHaveAttribute('aria-labelledby')
    expect(within(lists[2]).getByRole('link')).toHaveTextContent('About')
    expect(toc.querySelector('a[aria-current]')).toHaveTextContent('HTTPS')
  })

  it('keeps one plain list for sections without groups', () => {
    render(<SettingsToc sections={grouped.map(({ group: _g, ...s }) => s)} label="Sections" />)
    expect(screen.queryByRole('heading')).toBeNull()
    expect(document.querySelector('#settings-toc > ul')).not.toBeNull()
  })

  it('shows a group\'s title with its first entry when the contents scroll back to it', () => {
    const layout = (current) => <SettingsLayout toc={<SettingsToc sections={grouped} label="Sections" current={current} />}><p>x</p></SettingsLayout>
    const { rerender } = render(layout('about'))
    const toc = document.getElementById('settings-toc')
    toc.scrollTo = vi.fn()
    Object.defineProperty(toc, 'clientHeight', { configurable: true, value: 100 })
    toc.scrollTop = 200
    Object.defineProperty(toc.querySelector('.toc-group'), 'offsetTop', { configurable: true, value: 40 })
    Object.defineProperty(toc.querySelector('[data-jump="general"]'), 'offsetTop', { configurable: true, value: 64 })
    rerender(layout('general'))
    expect(toc.scrollTo.mock.calls.at(-1)[0].top).toBeLessThanOrEqual(40)
  })

  it('groups the phone select the same way', () => {
    render(<SettingsJump sections={grouped} />)
    const select = screen.getByLabelText('sectioned.jumpLabel')
    expect([...select.children].map((c) => [c.tagName, c.label, [...c.querySelectorAll('option')].map((o) => o.value)])).toEqual([
      ['OPTGROUP', 'Instance', ['general', 'https']], ['OPTGROUP', 'Security', ['sso']], ['OPTION', 'About', []]])
  })
})

describe('settings table of contents taller than the page', () => {
  const many = Array.from({ length: 19 }, (_, i) => ({ id: `s${i}`, label: `Section ${i}`, icon: 'settings' }))
  const layout = (current) => <SettingsLayout toc={<SettingsToc sections={many} label="Sections" current={current} />}><p>x</p></SettingsLayout>

  it('keeps to the height the page shows, less the scroll area\'s bottom padding, and follows its resize', () => {
    render(layout())
    const view = document.getElementById('view-scroll')
    const toc = document.getElementById('settings-toc')
    view.style.paddingBottom = '24px'
    Object.defineProperty(view, 'clientHeight', { configurable: true, value: 600 })
    fireEvent(window, new Event('resize'))
    expect(toc.style.maxHeight).toBe('576px')
    Object.defineProperty(view, 'clientHeight', { configurable: true, value: 400 })
    fireEvent(window, new Event('resize'))
    expect(toc.style.maxHeight).toBe('376px')
  })

  it('scrolls itself to the entry shown when it lies past its edge, and leaves it when it is in view', () => {
    const { rerender } = render(layout('s0'))
    const toc = document.getElementById('settings-toc')
    toc.scrollTo = vi.fn()
    Object.defineProperty(toc, 'clientHeight', { configurable: true, value: 300 })
    const link = (id) => toc.querySelector(`[data-jump="${id}"]`)
    many.forEach((s, i) => {
      Object.defineProperty(link(s.id), 'offsetTop', { configurable: true, value: i * 38 })
      Object.defineProperty(link(s.id), 'offsetHeight', { configurable: true, value: 36 })
    })
    rerender(layout('s18'))
    expect(toc.scrollTo).toHaveBeenLastCalledWith(expect.objectContaining({ top: 18 * 38 + 36 - 300 + 8 }))
    toc.scrollTop = 18 * 38 + 36 - 300 + 8
    toc.scrollTo.mockClear()
    rerender(layout('s17'))
    expect(toc.scrollTo).not.toHaveBeenCalled()
    rerender(layout('s1'))
    expect(toc.scrollTo).toHaveBeenLastCalledWith(expect.objectContaining({ top: 38 - 8 }))
  })
})

describe('settings table of contents that follows the reading', () => {
  const secs = [{ id: 'updates', label: 'Updates', icon: 'download' }, { id: 'scheduler', label: 'Scheduler', icon: 'clock' }, { id: 'database', label: 'Database', icon: 'server' }]
  // Offsets of the frames in the scroll area, whose top is at y 100; it scrolls 2200 px (3000 tall, 800 shown)
  let offset, height, frames, observers, hidden, margins
  const offsetParent = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetParent')
  beforeEach(() => {
    offset = { updates: 0, scheduler: 900, database: 2500 }
    height = 3000
    frames = []
    observers = []
    hidden = new Set()
    margins = {}
    // One frame runs when the test says so; a hidden element has no offsetParent; a frame may have a scroll margin
    vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => frames.push(cb))
    vi.stubGlobal('ResizeObserver', class { constructor(cb) { this.cb = cb; this.targets = []; observers.push(this) } observe(t) { this.targets.push(t) } unobserve() {} disconnect() { this.cb = null } })
    Object.defineProperty(HTMLElement.prototype, 'offsetParent', { configurable: true, get() { return hidden.has(this) ? null : this.parentElement } })
    const style = window.getComputedStyle
    vi.spyOn(window, 'getComputedStyle').mockImplementation((el, pseudo) => {
      const s = style(el, pseudo)
      const m = margins[el.id]
      return m === undefined ? s : new Proxy(s, { get: (t, k) => (k === 'scrollMarginTop' ? `${m}px` : t[k]) })
    })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    Object.defineProperty(HTMLElement.prototype, 'offsetParent', offsetParent)
  })
  const setup = () => {
    const onJump = vi.fn()
    render(
      <SettingsLayout toc={<SettingsToc sections={secs} label="Sections" current="updates" follow onJump={onJump} />}>
        <SettingsJump sections={secs} current="updates" follow onJump={onJump} />
        {secs.map((s) => <SettingsFrame key={s.id} id={s.id} label={s.label}><p>x</p></SettingsFrame>)}
      </SettingsLayout>,
    )
    const view = document.getElementById('view-scroll')
    view.style.overflowY = 'auto'
    let y = 0
    Object.defineProperty(view, 'scrollHeight', { configurable: true, get: () => height })
    Object.defineProperty(view, 'clientHeight', { configurable: true, value: 800 })
    Object.defineProperty(view, 'scrollTop', { configurable: true, get: () => y, set: (v) => { y = v } })
    view.getBoundingClientRect = () => ({ top: 100, bottom: 900, left: 0, right: 1000, width: 1000, height: 800 })
    const rects = {}
    for (const s of secs) {
      rects[s.id] = vi.fn(() => ({ top: 100 + offset[s.id] - y }))
      document.getElementById(`set-sec-${s.id}`).getBoundingClientRect = rects[s.id]
    }
    const frame = () => act(() => { frames.splice(0).forEach((cb) => cb(0)) })
    // `hand`: a wheel first; else the page scrolls with no input event (a scroll bar, a reader, a jump)
    const scroll = (to, hand = false) => {
      if (hand) fireEvent.wheel(view)
      act(() => { y = to; fireEvent.scroll(view) })
      frame()
    }
    const end = () => act(() => { fireEvent(view, new Event('scrollend')) })
    const resize = () => { act(() => { window.dispatchEvent(new Event('resize')) }); frame() }
    // the sections' container changes height: what observes it hears it
    const layout = view.querySelector('.settings-layout')
    const grow = () => { act(() => { observers.filter((o) => o.targets.includes(layout)).forEach((o) => o.cb?.([])) }); frame() }
    const marked = () => screen.getAllByRole('link').filter((a) => a.getAttribute('aria-current') === 'true').map((a) => a.dataset.jump)
    const select = () => screen.getByLabelText('sectioned.jumpLabel').value
    const click = (name) => fireEvent.click(screen.getByRole('link', { name }))
    return { scroll, end, resize, grow, frame, click, marked, select, onJump, rects }
  }

  it('marks the last section begun under the top as the page scrolls, with no input event, the last one at its foot', () => {
    const { scroll, marked, select, onJump } = setup()
    expect(marked()).toEqual(['updates'])
    scroll(840)
    expect(marked()).toEqual(['updates'])
    scroll(880)
    expect(marked()).toEqual(['scheduler'])
    expect(select()).toBe('scheduler')
    // at the foot: the database's top is 400 px down, short of the line, and it is still the one marked
    scroll(2200)
    expect(marked()).toEqual(['database'])
    expect(select()).toBe('database')
    scroll(0, true)
    expect(marked()).toEqual(['updates'])
    expect(onJump).not.toHaveBeenCalled()
  })

  it('keeps a clicked link marked through its jump and after it, until a scroll follows', () => {
    const { scroll, end, resize, click, marked, select, onJump } = setup()
    scroll(2200)
    expect(marked()).toEqual(['database'])
    click(/Updates/)
    expect(onJump).toHaveBeenCalledWith('updates')
    expect(marked()).toEqual(['updates'])
    // the jump's own scroll passes the scheduler: the mark stays on the link clicked
    scroll(1500)
    expect(marked()).toEqual(['updates'])
    scroll(0)
    end()
    expect(marked()).toEqual(['updates'])
    // a jump that ends at the foot: the link clicked wins over the foot's rule, through a resize too
    click(/Scheduler/)
    scroll(2200)
    end()
    expect(marked()).toEqual(['scheduler'])
    resize()
    expect(marked()).toEqual(['scheduler'])
    // the jump over, a scroll with no input event moves the mark again
    scroll(1000)
    expect(marked()).toEqual(['scheduler'])
    scroll(2200)
    expect(marked()).toEqual(['database'])
    // a jump from the phone select keeps its section the same way
    fireEvent.change(screen.getByLabelText('sectioned.jumpLabel'), { target: { value: 'scheduler' } })
    scroll(2200)
    end()
    expect(select()).toBe('scheduler')
    scroll(100)
    expect(marked()).toEqual(['updates'])
  })

  it('ends a jump after a pause of its scroll where the browser has no scrollend', () => {
    const own = Object.getOwnPropertyDescriptor(window, 'onscrollend')
    delete window.onscrollend
    try {
      const { scroll, click, marked } = setup()
      click(/Scheduler/)
      scroll(1500)
      act(() => { vi.advanceTimersByTime(100) })
      // still within the jump: its scroll moves nothing
      scroll(2200)
      expect(marked()).toEqual(['scheduler'])
      act(() => { vi.advanceTimersByTime(100) })
      expect(marked()).toEqual(['scheduler'])
      act(() => { vi.advanceTimersByTime(100) })
      scroll(0)
      expect(marked()).toEqual(['updates'])
    } finally {
      if (own) Object.defineProperty(window, 'onscrollend', own)
    }
  })

  it('holds a jump through a scroll that pauses less than its delay where the browser has no scrollend', () => {
    const own = Object.getOwnPropertyDescriptor(window, 'onscrollend')
    delete window.onscrollend
    try {
      const { scroll, click, marked } = setup()
      click(/Scheduler/)
      // a smooth jump: each step comes 100 ms after the last, under the 150 ms that end it
      for (const to of [300, 600, 900]) {
        act(() => { vi.advanceTimersByTime(100) })
        scroll(to)
        expect(marked(), String(to)).toEqual(['scheduler'])
      }
    } finally {
      if (own) Object.defineProperty(window, 'onscrollend', own)
    }
  })

  it('lets a wheel during a jump end it: the mark follows the hand at once', () => {
    const { scroll, click, marked } = setup()
    click(/Database/)
    scroll(1500)
    expect(marked()).toEqual(['database'])
    scroll(880, true)
    expect(marked()).toEqual(['scheduler'])
  })

  it('follows a scroll the jump swallowed once the jump is over, when it moved the page off the section', () => {
    const { scroll, frame, click, marked } = setup()
    click(/Scheduler/)
    scroll(900)
    // a scroll bar moves the page back to the top while the jump still holds; no scrollend comes
    scroll(0)
    expect(marked()).toEqual(['scheduler'])
    act(() => { vi.advanceTimersByTime(1000) })
    frame()
    expect(marked()).toEqual(['updates'])
  })

  it('marks again when the window is resized or the page grows without a scroll', () => {
    const { scroll, resize, grow, marked } = setup()
    scroll(880)
    expect(marked()).toEqual(['scheduler'])
    // a wider window: the frames above get shorter or taller, the scheduler starts further down
    offset.scheduler = 1000
    resize()
    expect(marked()).toEqual(['updates'])
    offset.scheduler = 900
    scroll(2200)
    expect(marked()).toEqual(['database'])
    // at the foot, sections drawn late make the page taller: no longer the foot, the scheduler is the one read
    height = 3600
    offset.database = 3100
    grow()
    expect(marked()).toEqual(['scheduler'])
  })

  it('takes a frame\'s scroll margin off its top', () => {
    const { scroll, marked } = setup()
    margins['set-sec-scheduler'] = 100
    // the scheduler's top is 200 px down, 100 px once its margin is off: within the line
    scroll(800)
    expect(marked()).toEqual(['scheduler'])
  })

  it('computes once a frame, and only for the contents in view', () => {
    const { scroll, resize, frame, marked, select, rects } = setup()
    hidden.add(document.querySelector('.settings-jump'))
    const view = document.getElementById('view-scroll')
    for (const to of [600, 700, 800, 880, 890]) act(() => { view.scrollTop = to; fireEvent.scroll(view) })
    expect(rects.scheduler).not.toHaveBeenCalled()
    frame()
    expect(rects.scheduler).toHaveBeenCalledTimes(1)
    expect(marked()).toEqual(['scheduler'])
    // the phone's select, hidden, is not followed; shown again (a narrower window), it catches up
    expect(select()).toBe('updates')
    hidden.clear()
    resize()
    expect(select()).toBe('scheduler')
    scroll(0)
    expect(select()).toBe('updates')
  })
})

describe('jumpTo', () => {
  it('lands a link quietly: the title holds the focus without its outline until it loses it', () => {
    render(<SettingsFrame id="email" label="SMTP"><button type="button">next</button></SettingsFrame>)
    const title = document.getElementById('set-title-email')
    jumpTo('email', { quiet: true })
    expect(document.activeElement).toBe(title)
    expect(title).toHaveAttribute('data-quiet-focus')
    screen.getByRole('button', { name: 'next' }).focus()
    expect(title).not.toHaveAttribute('data-quiet-focus')
    jumpTo('email')
    expect(title).not.toHaveAttribute('data-quiet-focus')
  })
})
