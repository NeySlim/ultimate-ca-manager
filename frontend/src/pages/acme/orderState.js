import { stateLabel } from '../../lib/stateLabel'

const TONES = { valid: 'good', issued: 'good', ready: 'good', pending: 'warn', processing: 'warn', validating: 'warn', invalid: 'bad' }

/** Whether the CA refused the CSR of a client order, for certain: it waits for another key. */
export const isCsrRefused = (order) => Boolean(order.finalize_problem?.csr_refused)

const BEFORE_REQUEST = ['pending', 'processing', 'validating', 'ready']
/** Whether UCM still has to make the key of *order*, with its CSR: not once a key was sent, even by a version that kept no CSR. */
export const makesKeyLater = (order) => BEFORE_REQUEST.includes(String(order.status || '').toLowerCase())
  && !order.certificate_id && !order.is_proxy_order && !order.holds_sent_key
  && order.key_source !== 'csr' && !(order.key_source === 'reuse' && order.source_certificate_id)

/** The state of a client order as a pill: `{ label, tone }`; ready at the CA with a refused CSR is not ready. */
export function orderState(t, order) {
  const status = String(order.status || '').toLowerCase()
  if (status === 'ready' && isCsrRefused(order)) return { label: t('acme.stateCsrRefused'), tone: 'bad' }
  if (status === 'error') return { label: t('common.error'), tone: 'bad' }
  return { label: stateLabel(t, order.status), tone: TONES[status] || 'muted' }
}
