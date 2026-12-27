/** How an approval request is named, on the approvals page, in the overview's queue and in the bell. */
import { compactAgo } from './relativeTime'

export const PROTOCOL_TYPES = ['acme_order', 'est_enroll', 'scep_request', 'wstep_request']
export const REQUEST_TYPES = ['certificate', 'csr', 'renewal', 'revocation', 'ca_revocation', 'cross_revocation', ...PROTOCOL_TYPES]

// A reason given to a CA or cross-certificate already revoked reads as such, not as a revocation
const REASON_ONLY_TYPES = ['ca_revocation', 'cross_revocation']

/** The type's wording ("CSR to sign"), the raw type when it is not known. */
export const typeLabel = (req, t) => {
  if (!REQUEST_TYPES.includes(req?.request_type)) return req?.request_type || ''
  const reasonOnly = req.request_summary?.reason_only === true && REASON_ONLY_TYPES.includes(req.request_type)
  return t(`approvals.work.what.${req.request_type}${reasonOnly ? '_reason' : ''}`)
}

// Every CN of a subject with several: the one that brought the policy may not be the one that names it
export const subjectOf = (req) => (req?.request_summary?.common_names?.length > 1
  ? req.request_summary.common_names.join(', ') : req?.request_summary?.cn || `#${req?.id}`)

// "CSR to sign: payments.example.com"; the separator follows the language (work.sep)
export const requestTitle = (req, t) => `${typeLabel(req, t)}${t('work.sep')}${subjectOf(req)}`

export function requesterOf(req, t) {
  if (req?.requester_username) return req.requester_username
  return req?.request_summary?.trigger === 'auto' ? t('approvals.work.scheduler') : t('approvals.work.unknownRequester')
}

/** "Requested by alice 2 h ago", in minutes under an hour. */
export const requestedLine = (req, t) => t('approvals.work.requestedBy', { user: requesterOf(req, t), ago: compactAgo(req?.created_at, t, { minutes: true }) })
