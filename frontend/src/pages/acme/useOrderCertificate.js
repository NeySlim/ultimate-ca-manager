import { useEffect, useState } from 'react'
import { certificatesService } from '../../services'

/** The certificate of a client *order*, read again once renewed in its row; null without one, or when the account may not read it. */
export function useOrderCertificate(order) {
  const id = order?.certificate_id || null
  const revision = [order?.status, order?.last_renewal_at, order?.updated_at].join('|')
  const [held, setHeld] = useState({ id: null, cert: null })
  useEffect(() => {
    if (!id) return undefined
    let live = true
    certificatesService.getById(id)
      .then((res) => { if (live) setHeld({ id, cert: res?.data || null }) })
      .catch(() => { if (live) setHeld({ id, cert: null }) })
    return () => { live = false }
  }, [id, revision])
  return id && held.id === id ? held.cert : null
}
