/**
 * What the manual expiry check did: skipped (another HA node holds the run), nothing sent because
 * the alerts have no recipient, or the alerts it sent.
 */
export function expiryCheckOutcome(data) {
  if (data?.status === 'skipped') return { skipped: true }
  const count = (data?.cert_expiring?.notified || 0) + (data?.crl_expiring?.notified || 0) + (data?.alerts_sent || 0)
  // "No e-mail sent" only when nothing at all was sent (CRL alerts may have gone out)
  return { skipped: false, noRecipient: count === 0 && data?.cert_expiring?.skipped === 'no_recipients', count }
}
