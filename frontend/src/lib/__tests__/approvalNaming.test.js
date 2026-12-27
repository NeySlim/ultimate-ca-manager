/** The names of an approval request, shared by the Approvals page, the overview queue and the bell. */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { requestedLine, subjectOf } from '../approvalNaming'

const t = (k, o) => (o?.ago !== undefined ? `${k}:${o.user}:${o.ago}` : o?.count !== undefined ? `${k}=${o.count}` : k)

afterEach(() => vi.useRealTimers())

describe('subjectOf', () => {
  it.each([
    [{ cn: 'bob.test', common_names: ['bob.test', 'db.test'] }, 'bob.test, db.test'],
    [{ cn: 'bob.test', common_names: [] }, 'bob.test'],
    [{ cn: 'bob.test' }, 'bob.test'],
    [{ common_names: [] }, '#7'],
  ])('%j reads %s', (request_summary, text) => {
    expect(subjectOf({ id: 7, request_summary })).toBe(text)
  })
})

describe('requestedLine', () => {
  it('counts minutes under an hour: a request just sent is not « 1 h ago »', () => {
    vi.useFakeTimers({ now: new Date('2026-12-26T12:00:00Z') })
    const at = (created_at) => requestedLine({ requester_username: 'olivia', created_at }, t)
    expect(at('2026-12-26T11:55:00Z')).toBe('approvals.work.requestedBy:olivia:time.compact.minutesAgo=5')
    expect(at('2026-12-26T09:00:00Z')).toBe('approvals.work.requestedBy:olivia:time.compact.hoursAgo=3')
  })
})
