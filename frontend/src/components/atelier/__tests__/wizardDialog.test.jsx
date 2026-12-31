/**
 * The frame every assistant shares: one call at a time, no close while it runs, the step title
 * focused when the step changes (not at the opening), each new problem in view and focused.
 */
import { useState } from 'react'
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, act, renderHook, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k) => k, i18n: { language: 'en' } }) }))

import { WizardDialog, useWizardRun } from '../WizardDialog'
import { Icon } from '../Icon'
import { WizardDialog as Exported, useWizardRun as ExportedRun } from '..'

const deferred = () => {
  let resolve, reject
  const promise = new Promise((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

describe('useWizardRun', () => {
  it('refuses a second run while the first is in flight, then takes the next one', async () => {
    const { result } = renderHook(() => useWizardRun())
    const first = deferred()
    const work = vi.fn(() => first.promise)
    const second = vi.fn(async () => {})
    let pending
    act(() => { pending = result.current.run(work) })
    expect(result.current.busy).toBe(true)
    expect(result.current.busyRef.current).toBe(true)
    await act(async () => { await result.current.run(second) })
    expect(second).not.toHaveBeenCalled()
    await act(async () => { first.resolve(); await pending })
    expect(result.current.busy).toBe(false)
    await act(async () => { await result.current.run(second) })
    expect(second).toHaveBeenCalledTimes(1)
    expect(work).toHaveBeenCalledTimes(1)
  })

  it('shows the refusal of a call, else the generic message, and clears it at the next run', async () => {
    const { result } = renderHook(() => useWizardRun())
    await act(async () => { await result.current.run(async () => { throw new Error('CA refused') }) })
    expect(result.current.error).toBe('CA refused')
    expect(result.current.busy).toBe(false)
    await act(async () => { await result.current.run(async () => { throw {} }) })
    expect(result.current.error).toBe('messages.errors.saveFailed.generic')
    await act(async () => { await result.current.run(async () => {}) })
    expect(result.current.error).toBe('')
  })

  it('ignores a close asked while a call runs', async () => {
    const { result } = renderHook(() => useWizardRun())
    const onClose = vi.fn()
    const call = deferred()
    let pending
    act(() => { pending = result.current.run(() => call.promise) })
    result.current.requestClose(onClose)
    expect(onClose).not.toHaveBeenCalled()
    await act(async () => { call.resolve(); await pending })
    result.current.requestClose(onClose)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('is exported with the dialog from the atelier index', () => {
    expect(Exported).toBe(WizardDialog)
    expect(ExportedRun).toBe(useWizardRun)
  })
})

const LABELS = ['One', 'Two', 'Three']

// A three-step assistant: Suivant runs `work` (a test-held promise), a refusal or a verdict shows as the problem
function Wizard({ work = async () => {}, onClose = () => {}, onFinish = () => {}, finishWork = null, nextDisabled = false, finishDisabled = false, startAt = 0 }) {
  const { busy, error, setError, run, requestClose } = useWizardRun()
  const [step, setStep] = useState(startAt)
  const [verdict, setVerdict] = useState(null)
  const [, bump] = useState(0)
  const go = (i) => { setError(''); setVerdict(null); setStep(i) }
  return (
    <WizardDialog title="Wizard" testId="wiz" steps={LABELS} step={step} progressLabel="Progress" busy={busy}
      titleId="wiz-title" intro={`intro ${step}`} onGo={go} onClose={() => requestClose(onClose)}
      carried={step === 1 ? <span>carried note</span> : null}
      error={error} errorId="wiz-error" problemTestId="wiz-problem" problemKeys={[verdict]}
      problem={verdict && <div role="alert">{verdict.text}</div>}
      onPrevious={() => go(step - 1)} onNext={() => run(async () => { await work(step); go(step + 1) })}
      nextId="wiz-next" finishId="wiz-finish" nextDisabled={nextDisabled} finishDisabled={finishDisabled}
      onFinish={finishWork ? () => run(finishWork) : onFinish}>
      <p>body {step}</p>
      <button type="button" onClick={() => setVerdict({ text: 'test failed' })}>verdict</button>
      <button type="button" id="elsewhere">elsewhere</button>
      <button type="button" onClick={() => bump((n) => n + 1)}>rerender</button>
    </WizardDialog>
  )
}

const title = () => document.getElementById('wiz-title')

describe('WizardDialog', () => {
  it('draws the dialog: steps, step title, introduction, carried notes, body and foot', () => {
    render(<Wizard startAt={1} />)
    const dialog = screen.getByTestId('wiz')
    expect(within(dialog).getByRole('list', { name: 'Progress' })).toHaveClass('steps')
    expect(title().tagName).toBe('H3')
    expect(title()).toHaveTextContent('Two')
    expect(dialog.querySelector('.wizard-intro')).toHaveTextContent('intro 1')
    expect(screen.getByText('carried note')).toBeInTheDocument()
    expect(screen.getByText('body 1')).toBeInTheDocument()
    expect(screen.getByText('atelier.wizard.keptNote')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'atelier.wizard.close' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'atelier.wizard.previous' })).toBeInTheDocument()
    expect(document.getElementById('wiz-next')).toHaveTextContent('atelier.wizard.next')
    // It only moves on: no write for the write guard
    expect(document.getElementById('wiz-next')).toHaveAttribute('data-write', 'false')
    expect(document.getElementById('wiz-finish')).toBeNull()
  })

  it('has no Précédent at the first step and Terminer instead of Suivant at the last', () => {
    const onFinish = vi.fn()
    const { unmount } = render(<Wizard />)
    expect(screen.queryByRole('button', { name: 'atelier.wizard.previous' })).toBeNull()
    unmount()
    render(<Wizard startAt={2} onFinish={onFinish} />)
    expect(document.getElementById('wiz-next')).toBeNull()
    const finish = screen.getByRole('button', { name: 'atelier.wizard.finish' })
    expect(finish.id).toBe('wiz-finish')
    fireEvent.click(finish)
    expect(onFinish).toHaveBeenCalledTimes(1)
  })

  it('keeps Suivant disabled while the step says it cannot go on', () => {
    const work = vi.fn(async () => {})
    render(<Wizard work={work} nextDisabled />)
    const next = document.getElementById('wiz-next')
    expect(next).toBeDisabled()
    expect(next).not.toHaveAttribute('aria-busy')
    fireEvent.click(next)
    expect(work).not.toHaveBeenCalled()
  })

  it('keeps Terminer disabled while the last step says it is not done', () => {
    const onFinish = vi.fn()
    render(<Wizard startAt={2} onFinish={onFinish} finishDisabled />)
    const finish = document.getElementById('wiz-finish')
    expect(finish).toBeDisabled()
    expect(finish).not.toHaveAttribute('aria-busy')
    fireEvent.click(finish)
    expect(onFinish).not.toHaveBeenCalled()
  })

  it('marks Terminer busy and disables it while its call runs', async () => {
    const held = deferred()
    const finishWork = vi.fn(() => held.promise)
    render(<Wizard startAt={2} finishWork={finishWork} />)
    const finish = document.getElementById('wiz-finish')
    fireEvent.click(finish)
    expect(finish).toBeDisabled()
    expect(finish).toHaveAttribute('aria-busy', 'true')
    await act(async () => { held.resolve(); await held.promise })
    expect(finish).not.toBeDisabled()
    expect(finishWork).toHaveBeenCalledTimes(1)
  })

  it('focuses the step title when the step changes, not at the opening', async () => {
    render(<Wizard />)
    expect(document.activeElement).not.toBe(title())
    await act(async () => { fireEvent.click(document.getElementById('wiz-next')) })
    expect(title()).toHaveTextContent('Two')
    expect(document.activeElement).toBe(title())
    document.getElementById('elsewhere').focus()
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    expect(document.activeElement).toBe(title())
  })

  it('marks Suivant busy and disables the foot and the steps while a call runs', async () => {
    const call = deferred()
    const onClose = vi.fn()
    render(<Wizard startAt={1} work={() => call.promise} onClose={onClose} />)
    const next = document.getElementById('wiz-next')
    expect(next).not.toHaveAttribute('aria-busy')
    fireEvent.click(next)
    expect(next).toHaveAttribute('aria-busy', 'true')
    expect(next).toBeDisabled()
    expect(screen.getByRole('button', { name: 'atelier.wizard.previous' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'atelier.wizard.close' })).toBeDisabled()
    // A step done is not reachable during the call
    expect(screen.queryByRole('button', { name: /One/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'common.closeWindow' }))
    expect(onClose).not.toHaveBeenCalled()
    await act(async () => { call.resolve() })
    expect(title()).toHaveTextContent('Three')
    expect(screen.getByRole('button', { name: /One/ })).toBeInTheDocument()
  })

  it('goes back to a step done from the step bar, and closes outside a call', () => {
    const onClose = vi.fn()
    render(<Wizard startAt={2} onClose={onClose} />)
    fireEvent.click(screen.getByRole('button', { name: /One/ }))
    expect(title()).toHaveTextContent('One')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.close' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('brings each new problem into view, focused, its refusal an alert', async () => {
    const scroll = vi.fn()
    // The dialog brings the alert into view too (AtelierDialog.refusal.test.jsx): the zone's own calls are counted
    const shows = () => scroll.mock.contexts.filter((el) => el.className === 'wizard-problem').length
    const before = Element.prototype.scrollIntoView
    Element.prototype.scrollIntoView = scroll
    try {
      render(<Wizard work={async () => { throw new Error('CA refused') }} />)
      expect(screen.queryByTestId('wiz-problem')).toBeNull()
      await act(async () => { fireEvent.click(document.getElementById('wiz-next')) })
      const zone = screen.getByTestId('wiz-problem')
      expect(zone).toHaveClass('wizard-problem')
      expect(screen.getByRole('alert')).toHaveTextContent('CA refused')
      expect(screen.getByRole('alert').id).toBe('wiz-error')
      expect(zone).toContainElement(screen.getByRole('alert'))
      expect(document.activeElement).toBe(zone)
      expect(shows()).toBe(1)

      // The same refusal again is a new problem: focused again
      document.getElementById('elsewhere').focus()
      await act(async () => { fireEvent.click(document.getElementById('wiz-next')) })
      expect(screen.getByRole('alert')).toHaveTextContent('CA refused')
      expect(document.activeElement).toBe(screen.getByTestId('wiz-problem'))

      // A problem the caller names (a failed test) is one too
      document.getElementById('elsewhere').focus()
      fireEvent.click(screen.getByRole('button', { name: 'verdict' }))
      expect(screen.getAllByRole('alert').map((a) => a.textContent)).toEqual(['CA refused', 'test failed'])
      expect(document.activeElement).toBe(screen.getByTestId('wiz-problem'))

      // A render that changes nothing of the problem leaves the focus where it is
      document.getElementById('elsewhere').focus()
      fireEvent.click(screen.getByRole('button', { name: 'rerender' }))
      expect(document.activeElement).toBe(document.getElementById('elsewhere'))
      expect(shows()).toBe(3)
    } finally {
      Element.prototype.scrollIntoView = before
    }
  })
})

describe('WizardDialog options', () => {
  const Bare = (props) => (
    <WizardDialog title="W" testId="wiz" steps={LABELS} step={2} progressLabel="P" titleId="wiz-title"
      onGo={() => {}} onClose={() => {}} onPrevious={() => {}} onFinish={() => {}} finishId="wiz-finish" {...props}>
      <p>body</p>
    </WizardDialog>
  )
  const carriedNote = () => screen.getByText('carried note').closest('.notice')
  const iconOf = (name) => render(<Icon name={name} />).container.querySelector('svg').innerHTML

  it('names the object it works on under the title, and nothing without it', () => {
    const { unmount } = render(<Bare subtitle="web.example.net" />)
    expect(screen.getByTestId('wiz').querySelector('.modal-head p')).toHaveTextContent('web.example.net')
    unmount()
    render(<Bare />)
    expect(screen.getByTestId('wiz').querySelector('.modal-head p')).toBeNull()
  })

  it('leaves Terminer out of the write guard unless the last step writes', () => {
    const { unmount } = render(<Bare />)
    expect(document.getElementById('wiz-finish')).toHaveAttribute('data-write', 'false')
    unmount()
    render(<Bare finishWrite />)
    expect(document.getElementById('wiz-finish')).toHaveAttribute('data-write', '')
  })

  it('shows the carried notes as a warning by default, or in the tone asked', () => {
    const { rerender } = render(<Bare carried={<span>carried note</span>} />)
    expect(carriedNote()).toHaveClass('notice', 'warn')
    expect(carriedNote()).toHaveAttribute('role', 'status')
    rerender(<Bare carried={<span>carried note</span>} carriedTone="success" />)
    expect(carriedNote()).toHaveClass('notice', 'success')
    expect(carriedNote()).not.toHaveClass('warn')
    const success = carriedNote().querySelector('svg').innerHTML
    rerender(<Bare carried={<span>carried note</span>} carriedTone="info" />)
    expect(carriedNote().className).toBe('notice')
    expect(carriedNote()).toHaveAttribute('role', 'status')
    const info = carriedNote().querySelector('svg').innerHTML
    expect(success).toBe(iconOf('check'))
    expect(info).toBe(iconOf('help'))
  })
})
