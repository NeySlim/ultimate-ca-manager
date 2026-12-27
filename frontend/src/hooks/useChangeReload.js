import { useCallback, useEffect, useRef } from 'react'

/**
 * `load` (a list's read, whose answer an own later read replaces), read again when the bus says `type` changed.
 * A change heard during a read waits for its end, then all of them cost one read: on an instance that issues without
 * a pause, each read replacing the one before would never show a row.
 */
export function useChangeReload(load, type) {
  const reading = useRef(0)
  const missed = useRef(false)
  const latest = useRef(null)
  const read = useCallback(async () => {
    reading.current += 1
    missed.current = false
    try {
      return await load()
    } finally {
      reading.current -= 1
      if (reading.current === 0 && missed.current) latest.current?.()
    }
  }, [load])
  useEffect(() => {
    latest.current = read
    const onChange = (e) => {
      if (e.detail?.type !== type) return
      if (reading.current > 0) missed.current = true
      else read()
    }
    window.addEventListener('ucm:data-changed', onChange)
    return () => { window.removeEventListener('ucm:data-changed', onChange); latest.current = null }
  }, [read, type])
  return read
}
