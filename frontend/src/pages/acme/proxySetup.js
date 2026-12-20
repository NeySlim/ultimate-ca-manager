/**
 * The rules of the proxy setup that the server applies too, kept beside the dialog that follows them:
 * zone entry, labels and slugs (services/acme/acme_proxy_account.py), the proxy contact e-mail
 * (api/v2/acme_client/proxy.py), the providers holding one TXT value, the path a proxy account takes.
 */

// The DNS providers whose SINGLE_TXT_VALUE is set (services/acme/dns_providers): a test compares the list
export const SINGLE_TXT_VALUE_TYPES = ['duckdns', 'freedns', 'hurricane']

// The DNS provider that writes no TXT record: no use to the proxy
export const NO_TXT_TYPES = ['manual']

const RESERVED_SLUGS = new Set(['directory', 'new-nonce', 'new-account', 'new-order', 'acct', 'authz', 'challenge',
  'order', 'cert', 'revoke-cert', 'key-change'])

const PRIVATE_TLDS = new Set(['local', 'lan', 'home', 'internal', 'intranet', 'corp', 'localdomain', 'localhost',
  'example', 'test', 'invalid', 'onion'])

/** The zones typed one per line or separated by commas: lower case, no `*.` nor final dot, each once. */
export function normalizeZones(text) {
  const out = []
  for (const raw of String(text || '').split(/[\s,;]+/)) {
    const zone = raw.trim().toLowerCase().replace(/^\*\./, '').replace(/\.$/, '')
    if (zone && !out.includes(zone)) out.push(zone)
  }
  return out
}

/** The zone name a domain entry stands for, its wildcard spelling included. */
export const bareZone = (domain) => String(domain || '').trim().toLowerCase().replace(/^\*\./, '').replace(/\.$/, '')

/** The slug the server derives from a label (slugify_proxy_label). */
export function slugifyLabel(label) {
  let slug = String(label || 'ca').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
  slug = slug.slice(0, 63) || 'ca'
  if (RESERVED_SLUGS.has(slug)) slug = `${slug}-ca`.slice(0, 63)
  return slug
}

/** `base`, or `base (2)`, `base (3)`… the first one no account holds (labels are unique). */
export function uniqueLabel(base, taken) {
  const used = new Set(taken.map((l) => String(l).trim().toLowerCase()))
  if (!used.has(base.trim().toLowerCase())) return base
  for (let n = 2; ; n++) {
    const candidate = `${base} (${n})`
    if (!used.has(candidate.toLowerCase())) return candidate
  }
}

/** Why the contact e-mail is refused (`format`, `private`), or null: the public CA needs a public domain. */
export function contactEmailProblem(email) {
  const value = String(email || '').trim()
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(value) || value.length > 254) return 'format'
  const tld = value.split('@').pop().toLowerCase().split('.').pop()
  return PRIVATE_TLDS.has(tld) ? 'private' : null
}

/**
 * How an account serves the proxy: `slug` (its own path already), `self` (it holds the default path),
 * `free` (the default path has no account: it takes it), `other` (another account holds it: own path).
 */
export function proxyActivation(account, settings) {
  if (account?.proxy_enabled && account?.proxy_slug) return 'slug'
  const holder = settings?.proxy_acme_account_id ?? null
  if (holder == null || holder === '') return 'free'
  return Number(holder) === Number(account?.id) ? 'self' : 'other'
}

/** The proxy directory of an account: its own path when it has one, else the default path (as LetsEncryptTab). */
export const proxyDirectoryUrl = (base, account) => (account?.proxy_enabled && account?.proxy_slug
  ? `${base}/${account.proxy_slug}/directory` : `${base}/directory`)
