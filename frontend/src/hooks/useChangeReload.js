import { useCallback, useEffect, useRef } from 'react'

/**
 * `load` (a list's read, whose answer an own later read replaces), read again when the bus says `type` changed.
 * A change heard during a read waits for its end, then all of them cost one read: on an instance that issues without
 * a pause, each read replacing the one before would never show a row. Only the last read is waited for: one of an
 * earlier filter may never answer.
 */
export function useChangeReload(load, type) {
  const last = useRef(0)
  const reading = useRef(false)
  const missed = useRef(false)
  const latest = useRef(null)
  const read = useCallback(async () => {
    const mine = ++last.current
    reading.current = true
    missed.current = false
    try {
      return await load()
    } finally {
      if (mine === last.current) {
        reading.current = false
        if (missed.current) latest.current?.()
      }
    }
  }, [load])
  useEffect(() => {
    latest.current = read
    const onChange = (e) => {
      if (e.detail?.type !== type) return
      if (reading.current) missed.current = true
      else read()
    }
    window.addEventListener('ucm:data-changed', onChange)
    return () => { window.removeEventListener('ucm:data-changed', onChange); latest.current = null }
  }, [read, type])
  return read
}
