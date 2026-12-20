/**
 * Whether automatic renewal will renew a certificate, read as the scheduler reads it
 * (backend/services/auto_renewal_service.py, get_certificates_for_renewal); both are held to
 * contracts/auto_renewal_coverage.json. The first reason that applies wins, in this order.
 */
export const COVERAGE_REASONS = ['acme_client', 'windows', 'no_key', 'source_excluded', 'too_short', 'no_expiry', 'covered', 'disabled', 'unknown']

const ACME_CLIENT_SOURCES = ['acme_client', 'letsencrypt']
const DAY_MS = 86400000
const DEFAULT_MIN_LIFETIME_SECONDS = 36 * 3600

const instant = (value) => {
  const ms = value ? Date.parse(value) : NaN
  return Number.isNaN(ms) ? null : ms
}

/**
 * `settings`: the answer of GET /settings/auto-renewal, or null when it could not be read.
 * Returns { reason, source, enabled, expires, renewFrom, due }; `renewFrom` is valid_to minus the shorter
 * of days_before_expiry and a third of the lifetime, as the scheduler's window; `due`: that window is
 * already open at `now`, so the next pass takes it.
 */
export function autoRenewalCoverage(certificate, settings, now = Date.now()) {
  const cert = certificate || {}
  // The certificate API reads a stored NULL source as manual
  const source = cert.source || 'manual'
  const validTo = instant(cert.valid_to)
  const validFrom = instant(cert.valid_from)
  const out = (reason, extra = {}) => ({
    reason, source, enabled: settings ? !!settings.enabled : null, expires: validTo == null ? null : new Date(validTo), ...extra,
  })

  // What the certificate is decides first: these renew elsewhere whatever the setting says
  if (ACME_CLIENT_SOURCES.includes(source)) return out('acme_client')
  if (cert.windows_profile_id != null) return out('windows')
  if (!cert.has_private_key) return out('no_key')
  if (!settings) return out('unknown')

  if (!(settings.renewal_sources || []).includes(source)) return out('source_excluded')
  const lifetime = validFrom != null && validTo != null ? validTo - validFrom : null
  const minLifetime = (settings.min_lifetime_seconds ?? DEFAULT_MIN_LIFETIME_SECONDS) * 1000
  if (lifetime != null && lifetime < minLifetime) return out('too_short')
  if (cert.no_expiry || validTo == null) return out('no_expiry')

  let window = (Number(settings.days_before_expiry) || 0) * DAY_MS
  if (lifetime != null && lifetime > 0) window = Math.min(window, lifetime / 3)
  const renewFrom = new Date(validTo - window)
  return out(settings.enabled ? 'covered' : 'disabled', { renewFrom, due: renewFrom.getTime() <= now })
}

export default autoRenewalCoverage
