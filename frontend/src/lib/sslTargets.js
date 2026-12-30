/**
 * The hosts the SSL Checker is given, one per line: a host, host:port, [IPv6]:port, a bare IPv6
 * address or an https URL. Read in the browser so a line that cannot be checked is named before
 * the first connection; each host is then checked by the server route as a single one.
 */
// The longest the server waits on one host that does not answer (contracts/ssl_check_deadline.json)
export const SSL_CHECK_SECONDS = 15

// Browsers open about six connections to a server over HTTP/1.1: two stay free for the rest of the interface
export const SSL_PARALLEL_CHECKS = 4

/** The longest `count` hosts can take, SSL_PARALLEL_CHECKS at a time, if none of them answers. */
export const maxCheckSeconds = (count) => Math.ceil(count / SSL_PARALLEL_CHECKS) * SSL_CHECK_SECONDS

// One host and port, whatever the case or a trailing dot: the list's own key, for its repeats and its rows
export const targetKey = (hostname, port) => `${String(hostname).toLowerCase().replace(/\.$/, '')}|${port}`
/** host:port as typed, an IPv6 address in brackets. */
export const hostText = ({ hostname, port }) => `${hostname.includes(':') ? `[${hostname}]` : hostname}:${port}`

const HOST = /^[^\s/@:[\]?#\\]+$/
const IPV6 = /^[0-9a-f:.]+$/i
const validPort = (value) => /^\d{1,5}$/.test(value) && Number(value) >= 1 && Number(value) <= 65535

function readLine(text, defaultPort) {
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) {
    if (!/^https:\/\//i.test(text)) return { reason: 'scheme' }
    // The port is read before URL does: it takes 0 and throws on 65536, which would read as a bad host
    // Credentials end at the last '@' of the authority, as URL reads them
    const authority = text.match(/^https:\/\/([^/?#]*)/i)[1].replace(/^.*@/, '')
    const given = authority.match(/^(?:\[[^\]]*\]|[^:[]*):(.*)$/)
    if (given && given[1] !== '' && !validPort(given[1])) return { reason: 'port' }
    let url
    try {
      url = new URL(text)
    } catch {
      return { reason: 'host' }
    }
    const hostname = url.hostname.replace(/^\[|\]$/g, '')
    if (!hostname) return { reason: 'host' }
    return { hostname, port: url.port ? Number(url.port) : 443 }
  }
  const bracketed = text.match(/^\[([^\]]*)\](?::(.*))?$/)
  if (bracketed) {
    if (!bracketed[1].includes(':') || !IPV6.test(bracketed[1])) return { reason: 'host' }
    if (bracketed[2] !== undefined && !validPort(bracketed[2])) return { reason: 'port' }
    return { hostname: bracketed[1], port: bracketed[2] !== undefined ? Number(bracketed[2]) : defaultPort }
  }
  // Two colons or more without brackets: a bare IPv6 address, which leaves no room for a port
  if ((text.match(/:/g) || []).length > 1) {
    return IPV6.test(text) ? { hostname: text, port: defaultPort } : { reason: 'host' }
  }
  const [host, port] = text.split(':')
  if (!HOST.test(host)) return { reason: 'host' }
  if (port !== undefined && !validPort(port)) return { reason: 'port' }
  return { hostname: host, port: port !== undefined ? Number(port) : defaultPort }
}

/**
 * { targets: [{ hostname, port, line }], invalid: [{ line, text, reason: 'host'|'port'|'scheme' }],
 * duplicates }: the same host and port given twice (case, trailing dot) counts once; no limit on
 * the number of entries (#480).
 */
export function parseSslTargets(text, portField = 443) {
  // The port field as a single check always read it: a number as given (the server bounds it), else 443
  const defaultPort = parseInt(portField, 10) || 443
  const targets = []
  const invalid = []
  const seen = new Set()
  let duplicates = 0
  String(text || '').split(/\r?\n/).forEach((raw, index) => {
    const entry = raw.trim()
    if (!entry) return
    const read = readLine(entry, defaultPort)
    if (read.reason) {
      invalid.push({ line: index + 1, text: entry, reason: read.reason })
      return
    }
    const key = targetKey(read.hostname, read.port)
    if (seen.has(key)) {
      duplicates += 1
      return
    }
    seen.add(key)
    targets.push({ hostname: read.hostname, port: read.port, line: index + 1 })
  })
  return { targets, invalid, duplicates }
}
