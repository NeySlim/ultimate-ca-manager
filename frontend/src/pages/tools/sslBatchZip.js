/**
 * The certificates of a checked host list, saved at once (#480): one PEM per host in a ZIP built in
 * the browser, and the plan of an import through the routes of a single one, each certificate sent once.
 */
import { sanitizeDownloadName } from '../../lib/filename'
import { hostText } from '../../lib/sslTargets'
import { certName, issuancePath, pemBundle } from './chain'
import { importTarget } from './importCertificate'

export const ZIP_NAME = 'ssl-certificates.zip'

/** The hosts whose check returned a certificate, as their own panel offers it: [{ host, leaf, path }]. */
export const savedHosts = (items) => items
  .filter((item) => item.data?.pem && item.data.chain?.length > 0)
  .map((item) => ({ item, host: hostText(item), leaf: item.data.chain[0], path: issuancePath(item.data.chain.slice(1)) }))

const fingerprint = (c) => c.fingerprints?.sha256 || c.pem

/**
 * [{ name, text }]: host_port.pem (-fullchain.pem with the chain), the bundle of the single download;
 * a name another already took, case ignored (Windows, macOS), takes -2, -3 before its extension.
 */
export function zipFiles(items, includeChain) {
  const suffix = includeChain ? '-fullchain.pem' : '.pem'
  const taken = new Set()
  return savedHosts(items).map(({ item, leaf, path }) => {
    const base = `${item.hostname}_${item.port}`
    let name = sanitizeDownloadName(base, suffix)
    for (let n = 2; taken.has(name.toLowerCase()); n += 1) name = sanitizeDownloadName(base, `-${n}${suffix}`)
    taken.add(name.toLowerCase())
    return { name, text: pemBundle(leaf, path, includeChain) }
  })
}

/** The ZIP of those files; zipSync only: the asynchronous API starts blob: workers the CSP refuses. */
export async function buildZip(files) {
  const { zipSync, strToU8 } = await import('fflate')
  return zipSync(Object.fromEntries(files.map(({ name, text }) => [name, strToU8(text)])))
}

/**
 * The import of a list, before anything is sent: sends [{ cert, kind, target }] each certificate
 * once (SHA-256), rows [{ host, name, target, send | blocked, sameAs }] one per host and per CA,
 * trusted [{ cert, hosts }] the distinct CAs bound for the trust store. A CA certificate served
 * without write:cas is not sent, and its chain neither, as on the host's own panel.
 */
export function importPlan(items, { includeChain, hasPermission }) {
  const trust = includeChain && hasPermission('write:truststore')
  const sends = []
  const rows = []
  const leaves = new Map()
  const cas = new Map()
  for (const { host, leaf, path } of savedHosts(items)) {
    const target = importTarget(leaf)
    if (leaf.is_ca && !hasPermission('write:cas')) {
      rows.push({ host, name: certName(leaf), target, blocked: true, leaf })
      continue
    }
    const first = leaves.get(fingerprint(leaf))
    if (first) rows.push({ host, name: certName(leaf), target, send: first.send, sameAs: first.host, leaf })
    else {
      const send = sends.push({ cert: leaf, kind: 'leaf', target }) - 1
      leaves.set(fingerprint(leaf), { send, host })
      rows.push({ host, name: certName(leaf), target, send, leaf })
    }
    if (!trust) continue
    for (const c of path) {
      const known = cas.get(fingerprint(c))
      if (known) {
        if (!known.hosts.includes(host)) known.hosts.push(host)
        continue
      }
      const send = sends.push({ cert: c, kind: 'ca', target: 'truststore' }) - 1
      const entry = { cert: c, hosts: [host] }
      cas.set(fingerprint(c), entry)
      rows.push({ hosts: entry.hosts, name: certName(c), target: 'truststore', send })
    }
  }
  return { sends, rows, trusted: [...cas.values()] }
}
