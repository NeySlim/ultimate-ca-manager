/**
 * The parts of a form: changes found key by key, the parts read at the save, not at their last count, each
 * by its own route; the browser's question before a reload or a close of the tab.
 */
import { describe, it, expect, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { SaveFormContext, changedKeys, useFieldErrors, useSaveFormState, useSavePart, useUnloadGuard } from '../useSaveParts'
import { dropAllDrafts, keepDraft, readDraft, setDraftOwner, signOutDrafts } from '../../lib/draftMemory'

describe('changedKeys', () => {
  it('finds what differs, empty and missing alike, objects by value', () => {
    expect(changedKeys({ a: '1', b: '', c: [1, 2], d: 3 }, { a: 1, c: [1, 2], d: 4 }, ['a', 'b', 'c', 'd'])).toEqual(['d'])
    expect(changedKeys({ a: 'x' }, {}, ['a'])).toEqual(['a'])
  })
})

let form
function Form({ children }) {
  form = useSaveFormState({ fallbackMessage: 'not saved' })
  return <SaveFormContext.Provider value={form.context}>{children}<output data-testid="changed">{form.changed.join()}</output></SaveFormContext.Provider>
}
function Part({ id, save, check }) {
  const [value, setValue] = useState('')
  const { errors, clearError } = useFieldErrors()
  useSavePart(id, { changed: value ? [`${id}.name`] : [], check, save: () => save(value), reset: () => setValue('') })
  return <input aria-label={id} data-error={errors[`${id}.name`]} value={value} onChange={(e) => { clearError(`${id}.name`); setValue(e.target.value) }} />
}
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
const changed = () => screen.getByTestId('changed').textContent
const save = async () => { let outcome; await act(async () => { outcome = await form.save() }); return outcome }

describe('useSaveFormState and useSavePart', () => {
  it('counts the changed keys of every part, drops those of a part that leaves', () => {
    const { rerender } = render(<Form>{[<Part key="a" id="a" />, <Part key="b" id="b" />]}</Form>)
    type('a', '1')
    type('b', '2')
    expect(changed()).toBe('a.name,b.name')
    rerender(<Form>{[<Part key="a" id="a" />]}</Form>)
    expect(changed()).toBe('a.name')
  })

  it('saves the last value typed, though the keys changed stayed the same, and only the parts that changed', async () => {
    const a = vi.fn().mockResolvedValue({ ok: true })
    const b = vi.fn()
    render(<Form><Part id="a" save={a} /><Part id="b" save={b} /></Form>)
    type('a', '1')
    type('a', '12')
    expect(await save()).toBe('saved')
    expect(a.mock.calls).toEqual([['12']])
    expect(b).not.toHaveBeenCalled()
  })

  it('sends nothing while a part has a field to correct, and names that field until it changes', async () => {
    const a = vi.fn()
    render(<Form><Part id="a" save={a} check={() => ({ 'a.name': 'too long' })} /></Form>)
    type('a', '1')
    expect(await save()).toBe('invalid')
    expect(a).not.toHaveBeenCalled()
    expect(screen.getByLabelText('a')).toHaveAttribute('data-error', 'too long')
    type('a', '2')
    expect(screen.getByLabelText('a')).not.toHaveAttribute('data-error')
  })

  it('gives each reason of a refusal once and goes on with the other parts', async () => {
    const c = vi.fn().mockResolvedValue({ ok: true })
    render(<Form>
      <Part id="a" save={() => ({ ok: false, message: 'busy' })} />
      <Part id="b" save={() => ({ ok: false, message: 'busy' })} />
      <Part id="c" save={c} />
    </Form>)
    for (const id of ['a', 'b', 'c']) type(id, '1')
    expect(await save()).toBe('refused')
    expect(form.refusal).toBe('busy')
    expect(c).toHaveBeenCalledTimes(1)
    act(() => form.reset())
    expect(form.refusal).toBeNull()
    expect(changed()).toBe('')
  })

  it('a save asked while one runs hears how that one ends, not that all is saved', async () => {
    let answer
    render(<Form><Part id="a" save={() => new Promise((resolve) => { answer = resolve })} /></Form>)
    type('a', '1')
    let first
    let second
    await act(async () => { first = form.save(); second = form.save() })
    await act(async () => { answer({ ok: false, message: 'no' }) })
    expect(await first).toBe('refused')
    expect(await second).toBe('refused')
  })

  it('sends a save once while it runs', async () => {
    let end
    const a = vi.fn(() => new Promise((resolve) => { end = resolve }))
    render(<Form><Part id="a" save={a} /></Form>)
    type('a', '1')
    act(() => { form.save(); form.save() })
    expect(a).toHaveBeenCalledTimes(1)
    await act(async () => end({ ok: true }))
  })
})

describe('draftMemory', () => {
  it('drops the drafts on sign-out and when another account signs in', () => {
    setDraftOwner('alice')
    keepDraft('k', 1)
    setDraftOwner('alice')
    expect(readDraft('k')).toBe(1)
    setDraftOwner('bob')
    expect(readDraft('k')).toBeUndefined()
    keepDraft('k', 2)
    signOutDrafts()
    expect(readDraft('k')).toBeUndefined()
    dropAllDrafts()
  })
})

describe('useUnloadGuard', () => {
  const Guarded = ({ active }) => { useUnloadGuard(active); return null }
  it.each([[true, true], [false, false]])('active %s: the browser asks before a reload or a close of the tab: %s', (active, asks) => {
    render(<Guarded active={active} />)
    const event = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(asks)
  })
})
