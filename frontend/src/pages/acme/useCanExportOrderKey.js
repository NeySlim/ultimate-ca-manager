/**
 * Whether the account may export the key of the certificate of *order*, as the export dialog tells it: a
 * right held on some CAs only counts for the CA of that certificate, read when it is needed.
 */
import { useEffect, useState } from 'react'
import { usePermission } from '../../hooks'
import { useCertificateCaId } from '../../hooks/useCertificateCa'
import { canExportPrivateKey } from '../../lib/exportPermissions'
import { certificatesService } from '../../services'

const RIGHT = 'read:private_keys'

export function useCanExportOrderKey(order) {
  const { hasPermission, canAny, canOnCa } = usePermission()
  const scoped = !hasPermission(RIGHT) && !!canAny?.(RIGHT)
  const id = (scoped && order?.certificate_id) || null
  const [read, setRead] = useState(null)
  useEffect(() => {
    if (!id) return undefined
    let live = true
    certificatesService.getById(id)
      .then((res) => { if (live) setRead({ id, cert: res?.data || null }) })
      .catch(() => { if (live) setRead({ id, cert: null }) })
    return () => { live = false }
  }, [id])
  const caId = useCertificateCaId(id && read?.id === id ? read.cert : null, scoped)
  return canExportPrivateKey('certificate', { hasPermission: (p) => (scoped ? canOnCa(p, caId) : hasPermission(p)) })
}
