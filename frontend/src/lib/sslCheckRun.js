/**
 * The checks of a list of hosts, SSL_PARALLEL_CHECKS at a time, started in the order of the list.
 */
import { SSL_PARALLEL_CHECKS } from './sslTargets'

/** How long the whole list retries a busy server (503) that answers no host in the meantime. */
export const BUSY_RETRY_LIMIT_SECONDS = 60
const BUSY_RETRY_SECONDS = 2
const RATE_LIMIT_SECONDS = 1

const waitMs = (error, fallback) => (error.retryAfter > 0 ? error.retryAfter : fallback) * 1000

/**
 * check(item) sends one check; onStart(item), then onEnd(item, outcome): { response }, { error }, or
 * null when `stopped()` came before an answer. A stop lets the requests already sent finish.
 */
export async function runChecks(items, check, { stopped, onStart, onEnd }) {
  let next = 0
  // The request limit (429) counts every check of this browser: all of them wait until then
  let resumeAt = 0
  // The first 503 since a host was last answered: once the limit is spent, the hosts left get one try each
  let busySince = null

  const waitUntil = async (time) => {
    while (!stopped() && Date.now() < time()) {
      await new Promise((resolve) => setTimeout(resolve, Math.min(250, Math.max(time() - Date.now(), 0))))
    }
    return !stopped()
  }

  const checkItem = async (item) => {
    let retryAt = 0
    while (await waitUntil(() => Math.max(retryAt, resumeAt))) {
      try {
        const response = await check(item)
        busySince = null
        return { response }
      } catch (error) {
        const now = Date.now()
        if (error?.status === 429) {
          const free = Math.max(resumeAt, now)
          resumeAt = Math.max(free, now + waitMs(error, RATE_LIMIT_SECONDS))
          // A wait the request limit imposes is no time the server was busy
          if (busySince !== null) busySince += resumeAt - free
          continue
        }
        if (error?.status !== 503) {
          busySince = null
          return { error }
        }
        busySince ??= now
        const end = busySince + BUSY_RETRY_LIMIT_SECONDS * 1000
        if (now >= end) return { error }
        retryAt = Math.min(now + waitMs(error, BUSY_RETRY_SECONDS), end)
      }
    }
    return null
  }

  const worker = async () => {
    while (next < items.length && await waitUntil(() => resumeAt)) {
      // Another worker may have taken the last host during the wait
      if (next >= items.length) return
      const item = items[next++]
      onStart(item)
      onEnd(item, await checkItem(item))
    }
  }
  await Promise.all(Array.from({ length: SSL_PARALLEL_CHECKS }, worker))
}
