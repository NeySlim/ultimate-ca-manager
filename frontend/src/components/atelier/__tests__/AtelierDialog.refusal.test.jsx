/**
 * A refusal drawn in a dialog is brought into view once the user has acted, whatever the dialog draws it with,
 * and kept there until the user takes the scroll back. Every dialog of the console is an AtelierDialog, so a new
 * one has it too: the last test refuses a dialog made any other way.
 */
import { useEffect, useState } from 'react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, act, fireEvent, screen } from '@testing-library/react'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k) => k }) }))

import { AtelierDialog } from '../AtelierDialog'

const observers = []
class FakeResizeObserver {
  constructor(callback) { this.callback = callback; observers.push(this) }
  observe() {}
  unobserve() {}
  disconnect() {}
}
const resize = () => act(() => { for (const o of observers) o.callback([], o) })
const settle = () => act(() => new Promise((r) => setTimeout(r, 0)))

let previous
let shown
beforeEach(() => {
  previous = global.ResizeObserver
  global.ResizeObserver = FakeResizeObserver
  shown = []
  Element.prototype.scrollIntoView = function scrollIntoView(options) { shown.push([this.textContent, options.block]) }
})
afterEach(() => {
  global.ResizeObserver = previous
  delete Element.prototype.scrollIntoView
  observers.length = 0
  vi.restoreAllMocks()
})

const alert = (text) => <p role="alert">{text}</p>
/** A form whose sending is refused, each time with the next of `texts`; `answer` draws the refusal, `foot` among the actions. */
function Refused({ answer = alert, texts = ['Refused'], before = null, foot = null }) {
  const [n, setN] = useState(0)
  const [busy, setBusy] = useState(false)
  return (
    <AtelierDialog title="D" onClose={() => {}}>
      <form onSubmit={(e) => { e.preventDefault(); setBusy(true); Promise.resolve().then(() => { setN((v) => v + 1); setBusy(false) }) }}>
        <input aria-label="name" />
        {before}
        {n > 0 && answer(texts[Math.min(n, texts.length) - 1])}
        <div className="modal-actions">{n > 0 && foot?.(texts[0])}<button type="submit" className="btn primary" disabled={busy}>Send</button></div>
      </form>
    </AtelierDialog>
  )
}
const send = async () => { fireEvent.click(screen.getByText('Send')); await settle() }

describe('a refusal in a dialog', () => {
  it.each([
    ['an alert', alert],
    ['a field error without a role', (text) => <p className="field-error">{text}</p>],
    ['a bad notice without a role', (text) => <div className="notice bad"><span>{text}</span></div>],
    ['a notice with an error in it, once', (text) => <div className="notice bad" role="alert"><p className="field-error">{text}</p></div>],
  ])('is brought into view: %s', async (_, answer) => {
    render(<Refused answer={answer} />)
    await settle()
    expect(shown).toEqual([])
    await send()
    expect(shown).toEqual([['Refused', 'nearest']])
  })

  it('is brought back when the content around it grows, until the user scrolls', async () => {
    render(<Refused />)
    await send()
    shown.length = 0
    await resize()
    expect(shown).toEqual([['Refused', 'nearest']])
    shown.length = 0
    fireEvent.wheel(screen.getByRole('dialog'))
    await resize()
    expect(shown).toEqual([])
  })

  it.each([['another refusal', ['First', 'Second'], 'Second'], ['the same one, word for word', ['Same'], 'Same']])(
    'is brought into view again when the request sent again meets %s', async (_, texts, last) => {
      render(<Refused texts={texts} />)
      await send()
      shown.length = 0
      fireEvent.pointerDown(screen.getByText('Send'))
      await send()
      expect(shown.at(-1)).toEqual([last, 'nearest'])
    })

  it('shows its beginning when it is taller than the room above the actions', async () => {
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(300)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function rect() {
      return { height: this.getAttribute('role') === 'alert' ? 290 : 0 }
    })
    render(<Refused />)
    await send()
    expect(shown).toEqual([['Refused', 'start']])
  })

  it('leaves alone what was there before, a statement another button shows, and an error met at the opening', async () => {
    function Opening() {
      const [failed, setFailed] = useState(false)
      const [stated, setStated] = useState(false)
      useEffect(() => { const read = setTimeout(() => setFailed(true), 0); return () => clearTimeout(read) }, [])
      return (
        <AtelierDialog title="D" onClose={() => {}}>
          <p className="notice bad">Standing</p>
          <input aria-label="name" />
          <button type="button" onClick={() => setStated(true)}>state</button>
          {failed && <p role="alert">Load failed</p>}
          {stated && <p className="notice bad">This stops the service</p>}
          <div className="modal-actions"><button type="button" className="btn primary">Send</button></div>
        </AtelierDialog>
      )
    }
    render(<Opening />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Load failed')
    fireEvent.click(screen.getByText('state'))
    await settle()
    expect(screen.getByText('This stops the service')).toBeInTheDocument()
    expect(shown).toEqual([])
  })

  it('follows a choice too: what refuses the value picked is shown', async () => {
    function Pick() {
      const [bad, setBad] = useState(false)
      return (
        <AtelierDialog title="D" onClose={() => {}}>
          <select aria-label="provider" onChange={() => setBad(true)}><option>a</option><option>b</option></select>
          {bad && alert('The token cannot be read')}
          <div className="modal-actions"><button type="button" className="btn primary">Send</button></div>
        </AtelierDialog>
      )
    }
    render(<Pick />)
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'b' } })
    await settle()
    expect(shown).toEqual([['The token cannot be read', 'nearest']])
  })

  it('leaves the scroll alone when it is drawn among the actions, always in view', async () => {
    render(<Refused answer={() => null} foot={alert} />)
    await send()
    expect(screen.getByRole('alert')).toHaveTextContent('Refused')
    await resize()
    expect(shown).toEqual([])
  })

  /** A form whose policies are read late: their refusal comes when `late()` is called. */
  function Late({ onReady, first = null }) {
    const [late, setLate] = useState(false)
    const [sent, setSent] = useState(false)
    useEffect(() => { onReady(() => act(() => setLate(true))) }, [onReady])
    return (
      <AtelierDialog title="D" onClose={() => {}}>
        <input aria-label="name" />
        <button type="button">more</button>
        {sent && first}
        {late && alert('No key is allowed')}
        <div className="modal-actions"><button type="button" className="btn primary" onClick={() => setSent(true)}>Send</button></div>
      </AtelierDialog>
    )
  }
  const typed = () => fireEvent.input(screen.getByLabelText('name'), { target: { value: 'a' } })

  it.each([['a button', 'more', null], ['a refusal that was read', 'Send', alert('Name taken')]])(
    'does not take the scroll from a user who types after %s', async (_, button, first) => {
      let late
      render(<Late onReady={(f) => { late = f }} first={first} />)
      fireEvent.click(screen.getByText(button))
      await settle()
      shown.length = 0
      typed()
      await late()
      await settle()
      expect(screen.getByText('No key is allowed')).toBeInTheDocument()
      expect(shown).toEqual([])
    })

  it('is still shown to a user who types while the request is answered', async () => {
    let late
    render(<Late onReady={(f) => { late = f }} />)
    fireEvent.click(screen.getByText('Send'))
    typed()
    await late()
    await settle()
    expect(shown).toEqual([['No key is allowed', 'nearest']])
  })

  it('is let go by a paste or a dictation, which press no key', async () => {
    render(<Refused />)
    await send()
    shown.length = 0
    typed()
    await resize()
    expect(shown).toEqual([])
  })

  it('is brought into view by the sending when it is a field error that came while typing', async () => {
    function Typed() {
      const [bad, setBad] = useState(false)
      const [busy, setBusy] = useState(false)
      return (
        <AtelierDialog title="D" onClose={() => {}}>
          <input aria-label="name" onChange={() => setBad(true)} />
          {bad && <p className="field-error">Too long</p>}
          <div className="modal-actions"><button type="button" className="btn primary" disabled={busy} onClick={() => setBusy(true)}>Send</button></div>
        </AtelierDialog>
      )
    }
    render(<Typed />)
    typed()
    await settle()
    expect(screen.getByText('Too long')).toBeInTheDocument()
    expect(shown).toEqual([])
    await send()
    expect(shown).toEqual([['Too long', 'nearest']])
  })

  it('is not a bad notice that stood there before the sending', async () => {
    render(<Refused before={<p className="notice bad">This deletes everything</p>} answer={() => null} />)
    await send()
    expect(shown).toEqual([])
  })

  it.each([['above', 'Refused above'], ['under', 'Refused under']])(
    'answered to a dialog drawn above another, is shown once by the one that draws it: %s', async (where, words) => {
      function Two() {
        const [bad, setBad] = useState(false)
        return (
          <AtelierDialog title="Under" onClose={() => {}}>
            {bad && where === 'under' && alert(words)}
            {(!bad || where === 'above') && (
              <AtelierDialog title="Above" onClose={() => {}}>
                {bad && alert(words)}
                <div className="modal-actions"><button type="button" className="btn primary" onClick={() => setBad(true)}>Send</button></div>
              </AtelierDialog>
            )}
          </AtelierDialog>
        )
      }
      render(<Two />)
      fireEvent.click(screen.getByText('Send'))
      await settle()
      expect(shown).toEqual([[words, 'nearest']])
    })
})

describe('the dialogs of the console', () => {
  it('are all drawn by AtelierDialog, which shows their refusals', () => {
    const sources = import.meta.glob(['/src/**/*.jsx', '!/src/**/__tests__/**'], { query: '?raw', import: 'default', eager: true })
    const code = (text) => text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
    const own = Object.entries(sources).filter(([, text]) => /<dialog[\s>]|\.showModal\(|\saria-modal="true"/.test(code(text))).map(([path]) => path)
    expect(Object.keys(sources).length).toBeGreaterThan(300)
    expect(own).toEqual(['/src/components/atelier/AtelierDialog.jsx'])
  })
})
