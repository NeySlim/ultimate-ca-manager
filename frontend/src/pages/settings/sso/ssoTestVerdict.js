// A provider test passes on data.success true, or on the status an older node still sends
export function ssoTestPassed(response) {
  const verdict = response?.data
  return verdict?.success === true || (verdict?.success !== false && verdict?.status === 'success')
}
