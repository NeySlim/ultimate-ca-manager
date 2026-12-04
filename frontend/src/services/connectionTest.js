/**
 * Connection tests: a failed test is a 400 problem of this type (the client already raises it);
 * a 2xx whose data says success: false (an older node during an HA upgrade) is raised the same way.
 */
export const CONNECTION_TEST_FAILED = 'urn:ucm:problem:connection-test-failed'

function verdictError(response) {
  const verdict = response.data
  const message = verdict.message || response.message || 'Connection test failed'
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
