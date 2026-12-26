// The tab's reads, in two parts that are forgotten together:
// - one request for the callers that open together on the same route (`sharedRequest`): only a caller
//   passing `reuseMs` joins one in flight or one that ended less than `reuseMs` ago;
// - the last answer of the routes listed below (`peekRead`), shown while the page asks again. It never
//   replaces the request: apiClient.get stores what the server answered and drops it on any refusal.
const entries = new Map()

// Each joiner gets its own copy: one caller sorting or editing its rows leaves the others' alone
const copy = (value) => {
  try { return JSON.parse(JSON.stringify(value)) } catch { return value }
}

// What a section opening with the page accepts: an answer the page itself just read
export const OPENING_REUSE_MS = 5000

export function sharedRequest(key, run, { reuseMs = 0 } = {}) {
  const hit = entries.get(key)
  if (hit && reuseMs > 0 && (hit.pending || Date.now() - hit.endedAt < reuseMs)) return hit.promise.then(copy)
  const entry = { pending: true, endedAt: 0 }
  entry.promise = Promise.resolve().then(run)
  entries.set(key, entry)
  entry.promise.then(
    () => { entry.pending = false; entry.endedAt = Date.now() },
    () => { if (entries.get(key) === entry) entries.delete(key) },
  )
  return entry.promise.then(copy)
}

export function dropSharedRequests() {
  entries.clear()
}

// ---------------------------------------------------------------------------------------------------
// Last answers. Memory of this tab only; keyed by account and full URL (filters, page, sort).

// Older than this, an answer is not shown at all
export const READ_MAX_AGE_MS = 5 * 60 * 1000
// The dashboard (about 12 routes), the reference data and the first page of two lists under a few
// filters fit; a list page is 80 KB at most (100 certificates), so the cache stays under 4 MB
export const READ_MAX_ENTRIES = 50

// Any event of the bus outdates them
const ANY = '*'

// The routes whose answer is kept, by path without query, with the `ucm:data-changed` resources they
// show. Lists and reference data only: no secret, token, export or download is ever on this list, and
// no route whose changes by another author no socket event announces (CSR, ACME, templates, HSM). The
// dashboard routes also show approvals and pending requests, which have no event: revalidation covers them.
const READ_ROUTES = {
  '/dashboard/stats': [ANY],
  '/dashboard/queue': [ANY],
  '/dashboard/health': [ANY],
  '/dashboard/compliance': [ANY],
  '/dashboard/issuance': [ANY],
  '/dashboard/expirations': [ANY],
  '/dashboard/revocation': [ANY],
  '/dashboard/certificate-trend': [ANY],
  '/dashboard/activity': [ANY],
  '/cas': ['ca', 'certificate', 'crl'],
  '/crl': ['ca', 'crl'],
  '/certificates/stats': ['certificate', 'ca'],
  '/certificates': ['certificate', 'ca'],
}
const KNOWN_RESOURCES = new Set(Object.values(READ_ROUTES).flat().filter((r) => r !== ANY))

const reads = new Map()
// Bumped by every forgetting: an answer to a request sent before it is never stored after it
let generation = 0
let account = null
// Events reach this tab only while its socket is up: without it, nothing is shown from memory
let live = false
let connected = false
// Writes of this tab not answered yet: a read answered meanwhile may predate them, so none is kept or shown
let writesInFlight = 0

/** The route's resources when its answer may be kept: listed path, first page, JSON body. */
export function readRoute(endpoint, options = {}) {
  if (options.responseType) return null
  const [path, query = ''] = String(endpoint).split('?')
  const resources = Object.prototype.hasOwnProperty.call(READ_ROUTES, path) ? READ_ROUTES[path] : null
  if (!resources) return null
  const params = new URLSearchParams(query)
  if ((params.get('page') ?? '1') !== '1' || Number(params.get('offset') || 0) !== 0) return null
  return resources
}

const keyOf = (endpoint) => `${account.key}\u0001${endpoint}`

/** Forgets every kept answer and every shared request, and outdates the reads in flight. */
export function forgetReads() {
  generation += 1
  reads.clear()
  entries.clear()
}

/** The account the tab reads as (null when none): another one, or other rights, forget everything. */
export function setReadAccount(next) {
  const normalized = next?.key ? { key: String(next.key), grant: String(next.grant ?? '') } : null
  if (normalized?.key !== account?.key || normalized?.grant !== account?.grant) forgetReads()
  account = normalized
}

/** The socket's state: an answer is shown only while it is up; any connection, the first one too,
 * forgets everything read while no event could be heard. The first keeps the requests the opening
 * page shares: they are seconds old. */
export function setLiveEvents(up) {
  if (up && connected) forgetReads()
  else if (up) {
    generation += 1
    reads.clear()
  }
  connected = connected || Boolean(up)
  live = Boolean(up)
}

/** What apiClient.get needs to keep the answer of this read, or null when it is not kept. */
export function beginRead(endpoint, options) {
  const resources = readRoute(endpoint, options)
  if (!resources || !account) return null
  return { key: keyOf(endpoint), account: account.key, generation, resources }
}

/** Runs a write of this tab: while it is under way, no answer is kept or shown. */
export async function duringWrite(run) {
  writesInFlight += 1
  forgetReads()
  try {
    return await run()
  } finally {
    writesInFlight = Math.max(0, writesInFlight - 1)
    forgetReads()
  }
}

export function keepRead(token, value) {
  if (!token || writesInFlight > 0 || token.generation !== generation || token.account !== account?.key) return
  reads.delete(token.key)
  reads.set(token.key, { value: copy(value), at: Date.now(), resources: token.resources })
  while (reads.size > READ_MAX_ENTRIES) reads.delete(reads.keys().next().value)
}

export function dropRead(token) {
  if (token) reads.delete(token.key)
}

/** A copy of the last answer of `endpoint` for this account, or undefined. */
export function peekRead(endpoint) {
  if (!live || !account) return undefined
  const key = keyOf(endpoint)
  const hit = reads.get(key)
  if (!hit) return undefined
  if (Date.now() - hit.at > READ_MAX_AGE_MS) {
    reads.delete(key)
    return undefined
  }
  return copy(hit.value)
}

/** What `peek` returns, undefined when it has nothing or fails: memory only ever adds a first display. */
export function remembered(peek) {
  try {
    return peek?.() ?? undefined
  } catch {
    return undefined
  }
}

/** Forgets the answers showing `resource`; an unnamed or unknown resource forgets them all. */
export function invalidateReads(resource) {
  if (!resource || !KNOWN_RESOURCES.has(resource)) {
    forgetReads()
    return
  }
  generation += 1
  entries.clear()
  for (const [key, hit] of reads) {
    if (hit.resources.includes(ANY) || hit.resources.includes(resource)) reads.delete(key)
  }
}

/** Back to the state of a new tab (tests). */
export function resetReads() {
  forgetReads()
  account = null
  live = false
  connected = false
  writesInFlight = 0
}

if (typeof window !== 'undefined') {
  window.addEventListener('ucm:data-changed', (event) => {
    invalidateReads(event?.detail?.type)
  })
}
