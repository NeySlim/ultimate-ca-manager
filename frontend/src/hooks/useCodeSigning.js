/** What code signing says of a certificate or an API key elsewhere in the console. Nothing is asked without read:code_signing. */
import { useEffect, useState } from 'react'
import { MAYBE, hasCodeSigningUsage } from '../lib/codeSigning'
import { codeSigningService } from '../services'

const NONE = []
export const SIGN_PERMISSION = 'sign:code_signing'

/** The signing profiles, [] until they are read or when `wanted` is false. */
export function useSigningProfiles(wanted) {
  const [profiles, setProfiles] = useState(NONE)
  useEffect(() => {
    if (!wanted) return undefined
    let live = true
    codeSigningService.getProfiles({ reuse: true }).then(({ data }) => { if (live) setProfiles(data || NONE) }).catch(() => {})
    return () => { live = false }
  }, [wanted])
  return wanted ? profiles : NONE
}

/** The profiles that hold the key of this certificate, an earlier version of theirs included. */
export function useCertificateProfiles(cert, allowed) {
  const profiles = useSigningProfiles(!!allowed && !!cert && hasCodeSigningUsage(cert))
  return profiles.filter((p) => p.certificate_refid === cert.refid || (cert.version_of_id != null && p.certificate?.id === cert.version_of_id))
}

/** { signed, maybe, since }: the files this very certificate signed or may have, whatever its profile is now; null while unknown. */
export function useSignedFiles(cert, allowed) {
  const id = cert?.thumbprint_sha256
  const wanted = !!allowed && !!id && hasCodeSigningUsage(cert)
  const [found, setFound] = useState(null)
  useEffect(() => {
    setFound(null)
    if (!wanted) return undefined
    let live = true
    const ask = (query) => codeSigningService.getSignatures({ certificate: id, page: 1, per_page: 1, ...query })
    const read = async () => {
      const [all, unsure] = await Promise.all([ask(), ask({ state: MAYBE })])
      const total = all.meta?.total ?? 0
      const maybe = unsure.meta?.total ?? 0
      // Newest first: the last page holds the oldest line
      const oldest = total > 1 ? await ask({ page: total }) : all
      if (live) setFound({ signed: Math.max(0, total - maybe), maybe, since: oldest.data?.[0]?.requested_at })
    }
    read().catch(() => {})
    return () => { live = false }
  }, [wanted, id])
  return found
}
