/** Reading what a request issues, when it is opened and before it is decided. */
import { useCallback, useEffect, useState } from 'react'
import { approvalsService } from '../../services'

// The types whose approval signs no certificate
export const ISSUE_NOTHING = ['revocation', 'ca_revocation', 'cross_revocation']
export const TERMS_CHANGED_PROBLEM = 'urn:ucm:problem:approval-terms-changed'

/**
 * The summary of *req* read by itself, its terms being those of now: `{ status, summary, error, again }`,
 * status 'reading' | 'ready' | 'failed'. A request that issues nothing, or decided, is ready as listed.
 */
export function useRequestTerms(req) {
  const live = req?.status === 'pending' && !ISSUE_NOTHING.includes(req.request_type)
  const [read, setRead] = useState(null)
  const [turn, setTurn] = useState(0)
  const key = live ? `${req.id}:${(req.approvals || []).length}:${turn}` : null
  useEffect(() => {
    if (!key) return undefined
    let current = true
    Promise.resolve(approvalsService.getById(req.id)).then(
      (res) => {
        if (current) setRead(res?.data ? { key, status: 'ready', summary: res.data.request_summary || {} } : { key, status: 'failed' })
      },
      (error) => { if (current) setRead({ key, status: 'failed', error: error?.message }) })
    return () => { current = false }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  const again = useCallback(() => setTurn((n) => n + 1), [])
  if (!key) return { status: 'ready', summary: req?.request_summary || {}, again }
  return { ...(read?.key === key ? read : { status: 'reading' }), again }
}
