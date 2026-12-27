/** Reading what a request issues, when it is opened and before it is decided. */
import { useCallback, useEffect, useState } from 'react'
import { approvalsService } from '../../services'

// The types whose approval signs no certificate
export const ISSUE_NOTHING = ['revocation', 'ca_revocation', 'cross_revocation']
export const TERMS_CHANGED_PROBLEM = 'urn:ucm:problem:approval-terms-changed'

/**
 * What *fetch* answers, read again for another *key* or at `again()`: `{ status, data, error, again }`,
 * status 'reading' | 'ready' | 'failed'. Without a key nothing is read: ready, without data.
 */
export function useTermsRead(id, fetch) {
  const [read, setRead] = useState(null)
  const [turn, setTurn] = useState(0)
  const key = id ? `${id}:${turn}` : null
  useEffect(() => {
    if (!key) return undefined
    let current = true
    Promise.resolve(fetch()).then(
      (res) => { if (current) setRead(res?.data ? { key, status: 'ready', data: res.data } : { key, status: 'failed' }) },
      (error) => { if (current) setRead({ key, status: 'failed', error: error?.message }) })
    return () => { current = false }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  const again = useCallback(() => setTurn((n) => n + 1), [])
  if (!key) return { status: 'ready', again }
  return { ...(read?.key === key ? read : { status: 'reading' }), again }
}

/** The approval *req* read by itself, `summary` being its request_summary: its terms are those of now or, for a
 * request decided before they were kept, those of its certificate. One that issues nothing is ready as listed. */
export function useRequestTerms(req) {
  const unread = req?.status === 'pending' || (req?.status === 'approved' && !req.request_summary?.terms)
  const live = unread && !ISSUE_NOTHING.includes(req.request_type)
  const read = useTermsRead(live ? `${req.id}:${(req.approvals || []).length}` : null, () => approvalsService.getById(req.id))
  return { ...read, summary: (live ? read.data : req)?.request_summary || {} }
}
