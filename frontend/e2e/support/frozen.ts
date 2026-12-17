import type { BrowserContext, Page, Route } from '@playwright/test'

type Kept = { status: number, headers: Record<string, string>, body: Buffer }
export type Frozen = Map<string, Kept>

// The session and the account's own state are read live: a replayed one would carry another session's token
const LIVE = /\/api\/v2\/(auth|account)\//
const CLOSED = /Test ended|has been closed|Target closed/

/** The answer given, unless the test, page or context ended meanwhile: then the route is dropped. */
async function fulfill(route: Route, answer: Kept) {
  try {
    await route.fulfill(answer)
  } catch (error) {
    if (!CLOSED.test(String((error as Error)?.message))) throw error
  }
}

/**
 * Every GET of the API answered, after its first time, as it was then (across the pages and contexts given the same
 * `kept`): a geometry measured twice reads the same counters, not the certificates other tests issue meanwhile.
 */
export async function freezeApi(target: Page | BrowserContext, kept: Frozen = new Map()) {
  await target.route('**/api/v2/**', async (route) => {
    const request = route.request()
    if (request.method() !== 'GET' || LIVE.test(request.url())) return route.fallback()
    const seen = kept.get(request.url())
    if (seen) return fulfill(route, seen)
    let answer: Kept, ok: boolean
    try {
      const response = await route.fetch()
      const headers = { ...response.headers() }
      // The body is kept decoded: its encoding and length headers would no longer describe it
      for (const h of ['content-encoding', 'content-length', 'transfer-encoding']) delete headers[h]
      answer = { status: response.status(), headers, body: await response.body() }
      ok = response.ok()
    } catch (error) {
      // A request still in flight when the test, page or context ends is dropped; any other failure is raised
      if (CLOSED.test(String((error as Error)?.message))) return route.abort().catch(() => {})
      throw error
    }
    if (ok) kept.set(request.url(), answer)
    return fulfill(route, answer)
  })
  return kept
}
