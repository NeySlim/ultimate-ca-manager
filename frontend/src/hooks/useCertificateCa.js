/**
 * The CA of a certificate, for rights held on some CAs only (#464): its `ca_id`, else the CA whose
 * refid is its `caref` among those whose certificates the account may read. Null until known, and
 * when `needed` is false: a right held on every CA asks for no CA.
 */
import { useEffect, useState } from 'react'
import { casService } from '../services'
import { caIdOf } from '../lib/caScope'

export function useCertificateCaId(cert, needed) {
  const direct = caIdOf(cert, [])
  const ask = !!needed && !!cert && direct === null && !!cert.caref
  const [list, setList] = useState(null)
  useEffect(() => {
    if (!ask || list) return undefined
    let live = true
    casService.getAll({ for: 'read:certificates', reuse: true })
      .then((res) => { if (live) setList(res?.data || []) })
      .catch(() => { if (live) setList([]) })
    return () => { live = false }
  }, [ask, list])
  if (direct !== null) return direct
  return ask && list ? caIdOf(cert, list) : null
}
