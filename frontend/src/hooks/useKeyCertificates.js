import { useEffect, useMemo, useState } from 'react'
import { casService } from '../services'
import { extractData } from '../lib/utils'

/** The reasons that say the key is in other hands (services/ca/key_certificates.py) */
const COMPROMISE = ['keyCompromise', 'cACompromise']

/**
 * { entries, selected, toggle, asked } for *ca*: entries is null while read, 'unknown' when it cannot be;
 * asked is undefined while the choice is the server's own rule. only: nothing but these is revoked, all ticked.
 */
export function useKeyCertificates(ca, reason, only = false) {
  const id = ca?.id
  const [entries, setEntries] = useState(id ? null : [])
  const [choice, setChoice] = useState(null)
  // Another reason, another rule: a choice made under the former one does not hold
  const touched = choice?.reason === reason ? choice.fingerprints : null
  useEffect(() => {
    if (!id) return undefined
    let live = true
    casService.getKeyCertificates(id)
      .then((res) => { if (live) setEntries((extractData(res) || []).filter((e) => !e.revoked && !e.expired)) })
      .catch(() => { if (live) setEntries('unknown') })
    return () => { live = false }
  }, [id])
  const ruled = useMemo(() => (Array.isArray(entries) && (only || COMPROMISE.includes(reason))
    ? entries.filter((e) => e.action === 'revoke').map((e) => e.fingerprint_sha256) : []), [entries, reason, only])
  const selected = touched || ruled
  const toggle = (fingerprint) => setChoice({ reason, fingerprints: selected.includes(fingerprint)
    ? selected.filter((f) => f !== fingerprint) : [...selected, fingerprint] })
  return { entries, selected, toggle, asked: touched || only ? selected : undefined }
}
