import { useEffect, useState } from 'react'

/** The CSR of an ACME order, which only its detail holds: `read(id)` fetches it, again when `revision` changes. */
export function useOrderCsr(id, read, revision) {
  const [held, setHeld] = useState({ id: null, csr: null })
  useEffect(() => {
    if (id == null || !read) return undefined
    let live = true
    Promise.resolve(read(id)).then((order) => { if (live) setHeld({ id, csr: order?.csr || null }) }, () => {})
    return () => { live = false }
  }, [id, read, revision])
  return held.id === id ? held.csr : null
}
