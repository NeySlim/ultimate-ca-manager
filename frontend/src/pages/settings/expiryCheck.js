/**
 * What the manual expiry check did: skipped (another HA node holds the run), nothing sent because
 * the alerts have no recipient, or the alerts it sent and the addresses it could not reach.
 */
export function expiryCheckOutcome(data) {
  if (data?.status === 'skipped') return { skipped: true }
  const sent = (kind) => data?.[kind]?.notified || 0
  const count = sent('cert_expiring') + sent('ca_expiring') + sent('crl_expiring')
  const missed = (data?.undelivered || []).map((u) => `${u.recipient} (${u.error})`)
  // "No e-mail sent" only when nothing at all was sent (CRL alerts may have gone out)
  return {
    skipped: false, noRecipient: count === 0 && data?.cert_expiring?.skipped === 'no_recipients', count,
    ...(missed.length > 0 && { undelivered: missed.join(', ') }),
  }
}
