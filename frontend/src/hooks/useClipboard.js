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
 * never falls back to a field of the page: without the clipboard API nothing is fetched.
 *
 * `copy(text, key)` resolves to a boolean; `isCopied(key)` drives the
 * transient "Copied!" badge, whose reset timer the hook owns and cancels on
 * unmount.
 */
import { useState, useCallback, useRef, useEffect } from 'react'

export function useClipboard(timeout = 2000) {
  const [copiedKey, setCopiedKey] = useState(null)
  const timerRef = useRef(null)

  // The reset timer belongs to the component: closing a detail panel right
  // after a copy would otherwise fire setCopiedKey on a tree that is gone.
  useEffect(() => () => {
    if (timerRef.current) clearTimeout(timerRef.current)
  }, [])

  const mark = useCallback((key) => {
    setCopiedKey(key)
    if (timerRef.current) clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => setCopiedKey(null), timeout)
  }, [timeout])

  const copy = useCallback(async (text, key = '_default') => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(String(text))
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
    const text = Promise.resolve(load())
    try {
      if (navigator.clipboard.write && window.ClipboardItem) {
        const blob = text.then((value) => new Blob([value], { type: 'text/plain' }))
        blob.catch(() => {}) // told below, whatever the browser does with the item
        await navigator.clipboard.write([new window.ClipboardItem({ 'text/plain': blob })])
      } else {
        await navigator.clipboard.writeText(await text)
      }
      mark(key)
      return true
    } catch {
      await text // a refusal of the server comes before the browser's
      return false
    }
  }, [mark])

  const isCopied = useCallback((key = '_default') => {
    return copiedKey === key
  }, [copiedKey])

  return { copy, copyLater, isCopied, copied: copiedKey !== null }
}
