import { useCallback, useEffect, useState } from 'react'
import { fetchListing } from '../../lib/fetchAllPages'
import { maySignCode } from '../../lib/codeSigning'
import { certificatesService } from '../../services'

const MAX = 5000
const NONE = { certificates: null, partial: null, failure: null }

/**
 * The certificates in force whose key UCM holds and that may sign code; null while they are read. The server lists no
 * usage, so each is opened here: `partial` ({ loaded, total, failed }) says when the newest MAX were, and not the others,
 * or when a page could not be read (`failed`).
 */
export function useSigningCertificates() {
  const [state, setState] = useState(NONE)
  const load = useCallback(() => {
    let live = true
    setState(NONE)
    fetchListing((page) => certificatesService.getAll({ ...page, has_private_key: true, status: ['valid', 'expiring'], sort_by: 'created_at', sort_order: 'desc' }), { perPage: 100, max: MAX })
      .then(({ rows, partial }) => { if (live) setState({ ...NONE, certificates: rows.filter(maySignCode), partial }) })
      .catch((failure) => { if (live) setState({ ...NONE, failure }) })
    return () => { live = false }
  }, [])
  useEffect(() => load(), [load])
  return { ...state, reload: load }
}
