import { useCallback } from 'react'
import { useInspector } from '../contexts'
import { usePermission } from '.'

/**
 * Whether the inspector may open an entity for the session (#464): a CA within the read:cas
 * scope; a certificate of the given CA (opts.caId) within the read:certificates scope, else when
 * that permission is held on any CA, the server answering within it; a trust store on every CA.
 */
export function useCanOpenEntity() {
  const { canRead, canAny, canOnCa } = usePermission()
  return useCallback((type, id, opts) => {
    if (!id) return false
    if (type === 'ca') return canOnCa('read:cas', id)
    if (type === 'certificate') {
      const caId = opts?.caId
      return caId === undefined ? canAny('read:certificates') : canOnCa('read:certificates', caId)
    }
    if (type === 'truststore') return canRead('truststore')
    return false
  }, [canRead, canAny, canOnCa])
}

/** Open an entity's detail in the inspector, from any page; true when it was opened. */
export function useOpenEntity() {
  const { openEntity } = useInspector()
  const canOpen = useCanOpenEntity()
  return useCallback((type, id, opts) => {
    if (!canOpen(type, id, opts)) return false
    // The CA only decides the check; the options argument is passed only when there is one left
    const { caId: _caId, ...rest } = opts || {}
    if (Object.keys(rest).length) openEntity(type, id, rest)
    else openEntity(type, id)
    return true
  }, [openEntity, canOpen])
}
