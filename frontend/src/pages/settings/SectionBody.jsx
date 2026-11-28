import { useEffect } from 'react'
import { SectionLoadContext } from '../../hooks/useSectionLoad'

/**
 * The body of a section: its placeholder until it may be drawn, then its components, whose
 * first reads are tracked; once they have started (this commit's effects), the section settles.
 */
export default function SectionBody({ id, ready, track, onReady, placeholder, children }) {
  useEffect(() => {
    if (!ready) return undefined
    let gone = false
    Promise.resolve().then(() => { if (!gone) onReady(id) })
    return () => { gone = true }
  }, [id, ready, onReady])
  return (
    <SectionLoadContext.Provider value={track}>
      {ready ? children : placeholder}
    </SectionLoadContext.Provider>
  )
}
