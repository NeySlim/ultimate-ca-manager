import { useContext, useLayoutEffect, useRef, useState } from 'react'
import { DockPemContext } from './dockSide'

/**
 * A PEM text in its frame: its lines are never cut. The panel around it, if any, makes room for them; narrower,
 * the frame scrolls, and is then a stop of the keyboard under its name (`label`), as a table is.
 */
export function PemFrame({ children, testId, label }) {
  const makeRoom = useContext(DockPemContext)
  const ref = useRef(null)
  const [scrolls, setScrolls] = useState(false)
  useLayoutEffect(() => { makeRoom?.() }, [makeRoom])
  useLayoutEffect(() => {
    const el = ref.current
    const measure = () => setScrolls(el.scrollWidth > el.clientWidth || el.scrollHeight > el.clientHeight)
    measure()
    if (typeof ResizeObserver !== 'function') return undefined
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [children])
  return (
    <div className="pem-frame">
      <pre ref={ref} className="code-preview" data-testid={testId} {...(scrolls && { role: 'region', tabIndex: 0, 'aria-label': label })}>{children}</pre>
    </div>
  )
}

export default PemFrame
