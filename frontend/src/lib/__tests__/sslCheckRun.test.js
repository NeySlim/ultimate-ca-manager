/** The SSL Checker's list, several hosts at a time (#531): order, stop, request limit, busy server. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { BUSY_RETRY_LIMIT_SECONDS, runChecks } from '../sslCheckRun'
import { maxCheckSeconds, SSL_CHECK_SECONDS, SSL_PARALLEL_CHECKS } from '../sslTargets'

const hosts = (n) => Array.from({ length: n }, (_, i) => `h${i}`)
const refusal = (status, retryAfter) => Object.assign(new Error(`refused ${status}`), { status, retryAfter })
const after = (seconds, value) => new Promise((resolve) => setTimeout(() => resolve(value), seconds * 1000))

let sent
let started
let outcomes
let stop
let ended
// answer(host, attempt) is the check; `sent` keeps [host, second it was sent]
function start(items, answer) {
  const began = Date.now()
  const attempts = {}
  sent = []
  started = []
  outcomes = {}
  stop = false
  ended = null
  runChecks(items, (host) => {
    sent.push([host, (Date.now() - began) / 1000])
    attempts[host] = (attempts[host] ?? 0) + 1
    return answer(host, attempts[host])
  }, { stopped: () => stop, onStart: (host) => { started.push(host) }, onEnd: (host, outcome) => { outcomes[host] = outcome } })
    .then(() => { ended = (Date.now() - began) / 1000 })
}
const run = (seconds) => vi.advanceTimersByTimeAsync(seconds * 1000)
const names = () => sent.map(([host]) => host)

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { vi.useRealTimers() })

describe('runChecks', () => {
  it('runs 4 checks at a time and takes the hosts in order', async () => {
    let open = 0
    let most = 0
    start(hosts(10), async () => {
      most = Math.max(most, ++open)
      await after(1)
      open -= 1
    })
    await run(0)
    expect(names()).toEqual(hosts(4))
    await run(10)
    expect(most).toBe(4)
    expect(names()).toEqual(hosts(10))
    expect(ended).toBe(3)
  })

  it.each([1, 4, 5, 30])('never takes longer than announced for %i silent hosts', async (n) => {
    start(hosts(n), async () => {
      await after(SSL_CHECK_SECONDS)
      throw refusal(400)
    })
    await run(1000)
    expect(ended).toBe(maxCheckSeconds(n))
  })

  it('lets the checks under way finish on a stop and starts no other', async () => {
    start(hosts(9), () => after(5, 'answered'))
    await run(1)
    stop = true
    await run(60)
    expect(names()).toEqual(hosts(4))
    expect(ended).toBe(5)
    expect(Object.keys(outcomes)).toEqual(hosts(4))
    expect(outcomes.h3).toEqual({ response: 'answered' })
  })

  it('makes every check wait on a request limit, then tries the refused host again', async () => {
    start(hosts(8), async (host, attempt) => {
      if (host === 'h1' && attempt === 1) throw refusal(429, 20)
      return after(1, host)
    })
    await run(19.5)
    expect(names()).toEqual(hosts(4))
    // Nor is a host shown as being checked in the meantime
    expect(started).toEqual(hosts(4))
    await run(10)
    // The three other checks, free since the first second, waited too
    expect(sent.slice(4).every(([, second]) => second >= 20)).toBe(true)
    expect(names().slice(4, 8).sort()).toEqual(['h1', 'h4', 'h5', 'h6'])
    expect(outcomes.h1).toEqual({ response: 'h1' })
    expect(Object.keys(outcomes)).toHaveLength(8)
  })

  it('keeps the longest wait when several checks are refused', async () => {
    const waits = { h0: 30, h1: 5, h2: 10, h3: 5 }
    start(hosts(4), async (host, attempt) => {
      if (attempt === 1) throw refusal(429, waits[host])
      return host
    })
    await run(60)
    expect(sent.slice(4).map(([, second]) => second)).toEqual([30, 30, 30, 30])
  })

  it.each([[429, 0], [429, undefined], [503, 0], [503, undefined]])('never retries at once (%i, Retry-After %s)', async (status, retryAfter) => {
    start(['h0'], async (host, attempt) => {
      if (attempt === 1) throw refusal(status, retryAfter)
      return host
    })
    await run(10)
    expect(sent[1][1]).toBeGreaterThanOrEqual(1)
    expect(outcomes.h0).toEqual({ response: 'h0' })
  })

  it('tries a host again while the server is busy, the other checks going on', async () => {
    start(hosts(6), async (host, attempt) => {
      if (host === 'h0' && attempt < 4) throw refusal(503)
      return after(0.5, host)
    })
    await run(1.5)
    expect(names()).toEqual(hosts(6))
    await run(20)
    expect(names().filter((host) => host === 'h0')).toHaveLength(4)
    expect(outcomes.h0).toEqual({ response: 'h0' })
  })

  it.each([undefined, 3600])('gives up once for the whole list on a server that stays busy (Retry-After %s)', async (retryAfter) => {
    start(hosts(100), async () => { throw refusal(503, retryAfter) })
    await run(BUSY_RETRY_LIMIT_SECONDS + 1)
    expect(ended).toBe(BUSY_RETRY_LIMIT_SECONDS)
    expect(Object.values(outcomes).filter((outcome) => outcome.error.status === 503)).toHaveLength(100)
    expect(names().filter((host) => host === 'h99')).toHaveLength(1)
  })

  it('counts the busy time again from zero once a host was answered', async () => {
    // h0 is refused for 50 s, h1 answers at 55 s, h2 is then refused for 30 s: 80 s in all, no failure
    const began = Date.now()
    const second = () => (Date.now() - began) / 1000
    start(hosts(3), async (host) => {
      if (host === 'h1') return after(55, host)
      if (second() < (host === 'h0' ? 50 : 85)) throw refusal(503)
      return host
    })
    await run(200)
    expect(outcomes.h2).toEqual({ response: 'h2' })
  })

  it('counts it again from zero once a host was refused for another reason', async () => {
    // Nothing but the refusal of h1, at 55 s, tells that the server is no longer busy
    const began = Date.now()
    start(hosts(2), async (host) => {
      if (host === 'h1') { await after(55); throw refusal(400) }
      if (Date.now() - began < 85000) throw refusal(503)
      return host
    })
    await run(200)
    expect(outcomes.h0).toEqual({ response: 'h0' })
  })

  it('leaves the waits of the request limit out of the busy time', async () => {
    const answers = [refusal(503), refusal(429, 60), refusal(503)]
    start(['h0'], async (host) => {
      if (answers.length) throw answers.shift()
      return host
    })
    await run(200)
    expect(outcomes.h0).toEqual({ response: 'h0' })
  })

  it.each([429, 503])('ends the wait of a %i on a stop, the host left unchecked', async (status) => {
    start(['h0'], async () => { throw refusal(status, 40) })
    await run(1)
    stop = true
    await run(1)
    expect(ended).not.toBeNull()
    expect(outcomes.h0).toBeNull()
    expect(sent).toHaveLength(1)
  })

  it('reports any other refusal without a second try', async () => {
    start(hosts(2), async (host) => {
      if (host === 'h0') throw refusal(400)
      return host
    })
    await run(1)
    expect(outcomes.h0.error.status).toBe(400)
    expect(sent).toHaveLength(2)
  })

  it('counts 4 parallel checks', () => {
    expect(SSL_PARALLEL_CHECKS).toBe(4)
  })
})
