import { useContext, useLayoutEffect } from 'react'
import { DockPemContext } from './dockSide'

/** A PEM text in its frame: its lines are never cut. The panel around it, if any, makes room for them; narrower, the frame scrolls. */
export function PemFrame({ children, testId }) {
  const makeRoom = useContext(DockPemContext)
  useLayoutEffect(() => { makeRoom?.() }, [makeRoom])
  return <div className="pem-frame"><pre className="code-preview" data-testid={testId}>{children}</pre></div>
}

export default PemFrame
