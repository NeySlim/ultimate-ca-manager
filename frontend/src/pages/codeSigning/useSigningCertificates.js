import { useCallback, useEffect, useState } from 'react'
import { fetchListing } from '../../lib/fetchAllPages'
import { maySignCode } from '../../lib/codeSigning'
import { certificatesService } from '../../services'

const MAX = 5000

/** The certificates in force whose key UCM holds and that may sign code; null while they are read. */
export function useSigningCertificates() {
  const [state, setState] = useState({ certificates: null, failure: null })
  const load = useCallback(() => {
    let live = true
    setState({ certificates: null, failure: null })
    fetchListing((page) => certificatesService.getAll({ ...page, has_private_key: true, status: ['valid', 'expiring'] }), { perPage: 100, max: MAX })
      .then(({ rows }) => { if (live) setState({ certificates: rows.filter(maySignCode), failure: null }) })
      .catch((failure) => { if (live) setState({ certificates: null, failure }) })
    return () => { live = false }
  }, [])
  useEffect(() => load(), [load])
  return { ...state, reload: load }
}
