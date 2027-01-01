/**
 * useClipboard - Centralized copy-to-clipboard hook
 *
 * The single copy path for the whole app: no surface calls the clipboard API
 * by hand any more. It matters because UCM is routinely served over plain
 * HTTP, where the async clipboard API does not exist at all — copying then
 * falls back to a hidden textarea, and `copy` answers false when even that is
 * refused, so callers can choose between their success and failure wording
 * instead of announcing a copy that never happened.
 *
 * `copyLater(load, key)` copies a secret still to be fetched: the write starts within the click, as Safari
 * asks, on the promise `load()` returns. It resolves to a boolean, throws what `load` throws, and
 * never falls back to a field of the page: without the clipboard API nothing is fetched. Any copy started
 * after it, anywhere on the page, or its component gone, gives it up: it then resolves to null.
 *
 * `copy(text, key)` resolves to a boolean; `isCopied(key)` drives the
 * transient "Copied!" badge, whose reset timer the hook owns and cancels on
 * unmount.
 */
import { useState, useCallback, useRef, useEffect } from 'react'

// One clipboard for the page: the secret still awaited, and the write the browser already holds
let awaited = null
let writing = null

const giveUpAwaited = () => awaited?.abort()

/** Resolves once no earlier write can land after the one to come. */
async function myTurn() {
  while (writing) await writing
}

/** Holds the writes to come until *write* settles. */
function hold(write) {
  const held = write.then(() => {}, () => {}).then(() => { if (writing === held) writing = null })
  writing = held
  return write
}

export function useClipboard(timeout = 2000) {
  const [copiedKey, setCopiedKey] = useState(null)
  const timerRef = useRef(null)
  const ownRef = useRef(null)

  // The reset timer belongs to the component: closing a detail panel right
  // after a copy would otherwise fire setCopiedKey on a tree that is gone.
  useEffect(() => () => {
    if (timerRef.current) clearTimeout(timerRef.current)
    ownRef.current?.abort()
  }, [])

  const mark = useCallback((key) => {
    setCopiedKey(key)
    if (timerRef.current) clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => setCopiedKey(null), timeout)
  }, [timeout])

  const copy = useCallback(async (text, key = '_default') => {
    giveUpAwaited()
    try {
      if (navigator.clipboard && window.isSecureContext) {
        if (writing) await myTurn()
        await hold(navigator.clipboard.writeText(String(text)))
      } else {
        // Fallback for non-secure contexts
        const textarea = document.createElement('textarea')
        textarea.value = String(text)
        textarea.style.position = 'fixed'
        textarea.style.opacity = '0'
        // Beside a modal dialog the page is inert, and an inert field cannot be selected
        const host = document.activeElement?.closest?.('dialog[open]') || document.body
        host.appendChild(textarea)
        textarea.select()
        // execCommand signals refusal by returning false, not by throwing:
        // ignoring it reported a copy that never reached the clipboard.
        const copiedByFallback = document.execCommand('copy')
        textarea.remove()
        if (!copiedByFallback) return false
      }
      mark(key)
      return true
    } catch {
      return false
    }
  }, [mark])

  const copyLater = useCallback(async (load, key = '_default') => {
    if (!navigator.clipboard || !window.isSecureContext) return false
    giveUpAwaited()
    const run = new AbortController()
    const { signal } = run
    awaited = run
    ownRef.current = run
    const givenUp = new Promise((_, reject) => { signal.addEventListener('abort', () => reject(signal.reason), { once: true }) })
    givenUp.catch(() => {})
    // A copy the user makes with the keyboard or the browser's menu counts as one
    for (const type of ['copy', 'cut']) document.addEventListener(type, () => run.abort(), { signal })
    const text = Promise.race([load(), givenUp])
    let write
    // The last check before the browser holds the text: past it, a later copy waits for this one
    const handOver = async () => {
      const value = await text
      await myTurn()
      signal.throwIfAborted()
      return value
    }
    try {
      if (navigator.clipboard.write && window.ClipboardItem) {
        const blob = handOver().then((value) => { hold(write); return new Blob([value], { type: 'text/plain' }) })
        blob.catch(() => {}) // told below, whatever the browser does with the item
        write = navigator.clipboard.write([new window.ClipboardItem({ 'text/plain': blob })])
      } else {
        write = handOver().then((value) => hold(navigator.clipboard.writeText(value)))
      }
      await Promise.race([write, givenUp])
      mark(key)
      return true
    } catch {
      try {
        await text // a refusal of the server comes before the browser's
      } catch (error) {
        if (!signal.aborted) throw error
      }
      return signal.aborted ? null : false
    } finally {
      if (awaited === run) awaited = null
      run.abort() // its listeners go with it
    }
  }, [mark])

  const isCopied = useCallback((key = '_default') => {
    return copiedKey === key
  }, [copiedKey])

  return { copy, copyLater, isCopied, copied: copiedKey !== null }
}
