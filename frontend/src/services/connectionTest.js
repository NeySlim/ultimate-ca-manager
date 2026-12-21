/**
 * Connection tests: a failed test is a 400 problem of this type (the client already raises it);
 * a 2xx whose data says success: false (an older node during an HA upgrade) is raised the same way.
 */
export const CONNECTION_TEST_FAILED = 'urn:ucm:problem:connection-test-failed'
// The label the server (test_verdict_response) and this client give a verdict with no words of its own
const DEFAULT_FAILURE = 'Connection test failed'

function verdictError(response) {
  const verdict = response.data
  const message = verdict.message || response.message || DEFAULT_FAILURE
  const error = new Error(message)
  error.data = {
    type: CONNECTION_TEST_FAILED, error: true, message,
    details: { reason: typeof verdict.reason === 'string' ? verdict.reason : 'failed' },
    data: verdict,
  }
  return error
}

// The method's answer passes only when it does not say success: false; the rest is left as it was
export function connectionTest(method) {
  return async function tested(...args) {
    const response = await method.apply(this, args)
    if (response && typeof response === 'object' && response.data && response.data.success === false) {
      throw verdictError(response)
    }
    return response
  }
}

export function isConnectionTestFailure(error) {
  return error?.data?.type === CONNECTION_TEST_FAILED
}

// details.reason of a failed test (unreachable, timeout, tls, auth, host_key_mismatch…), else null
export function testFailureReason(error) {
  return isConnectionTestFailure(error) ? (error.data.details?.reason || 'failed') : null
}

// The codes `connectionTest.reasons` puts in words, in every locale; the API's list stays open
export const REASON_CODES = [
  'unreachable', 'timeout', 'tls', 'auth', 'secret_unreadable', 'record_create_failed', 'record_delete_failed',
  'loopback_blocked', 'forbidden_target', 'not_https', 'unresolvable', 'failed',
]

/**
 * A reason code in words, then the server's or provider's own words as they came (« Answer: … », never
 * translated). An unknown code is the generic sentence for a test, and the message alone for a refusal.
 */
export function reasonText(t, reason, message = '', { test = true } = {}) {
  const code = REASON_CODES.includes(reason) ? reason : (test ? 'failed' : null)
  if (!code) return message
  const text = t(`connectionTest.reasons.${code}`)
  // The default label adds nothing to the code in words
  return message && message !== DEFAULT_FAILURE ? `${text} ${t('connectionTest.answer', { message })}` : text
}

// The text of a failed test or of a refusal that names its details.reason, else the refusal's message
export function failureText(t, error) {
  const raw = error?.data?.details?.reason
  const message = error?.data?.message || error?.message || ''
  return reasonText(t, typeof raw === 'string' ? raw : null, message, { test: isConnectionTestFailure(error) })
}
