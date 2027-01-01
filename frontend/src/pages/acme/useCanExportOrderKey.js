/**
 * Whether the account may export the key of *cert*, the certificate of an order, as the export dialog tells
 * it: a right held on some CAs only counts for the CA of that certificate.
 */
import { usePermission } from '../../hooks'
import { useCertificateCaId } from '../../hooks/useCertificateCa'
import { canExportPrivateKey } from '../../lib/exportPermissions'

const RIGHT = 'read:private_keys'

export function useCanExportOrderKey(cert) {
  const { hasPermission, canAny, canOnCa } = usePermission()
  const scoped = !hasPermission(RIGHT) && !!canAny?.(RIGHT)
  const caId = useCertificateCaId(scoped ? cert : null, scoped)
  return canExportPrivateKey('certificate', { hasPermission: (p) => (scoped ? canOnCa(p, caId) : hasPermission(p)) })
}
