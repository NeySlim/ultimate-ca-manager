import { describe, expect, it, vi } from 'vitest'
import { CABF_PROBLEM, cabfRefusalOf, findingText } from '../cabf'
import { reportFailure } from '../cabfReport'

const VIOLATION = { section: '6.3.2', code: 'cabf.validity', message: 'at most 199 days' }
const problem = (extra = {}) => Object.assign(new Error('Refused by the CA/Browser Forum mode'), {
  status: 400, data: { type: CABF_PROBLEM, detail: 'Refused', details: { br_version: '2.3.2', violations: [VIOLATION] }, ...extra },
})

describe('cabfRefusalOf', () => {
  it('reads the violations of the cabf-refused problem', () => {
    expect(cabfRefusalOf(problem())).toEqual({ brVersion: '2.3.2', violations: [VIOLATION] })
  })

  it('reads the refusal an approval carries in its result', () => {
    const result = { data: { certificate_issued: false, issue_error: 'Refused', issue_refusal: { type: CABF_PROBLEM, details: { br_version: '2.3.2', violations: [VIOLATION] } } } }
    expect(cabfRefusalOf(result)).toEqual({ brVersion: '2.3.2', violations: [VIOLATION] })
  })

  it('is null for another problem or a problem without violations', () => {
    expect(cabfRefusalOf(Object.assign(new Error('x'), { data: { type: 'urn:ucm:problem:fips-restricted' } }))).toBeNull()
    expect(cabfRefusalOf(problem({ details: { violations: [] } }))).toBeNull()
    expect(cabfRefusalOf(null)).toBeNull()
  })
})

describe('reportFailure', () => {
  const t = (key) => key

  it('shows the violations in a dialog instead of the one-line message', async () => {
    const notify = { showError: vi.fn(), showConfirm: vi.fn().mockResolvedValue(true) }
    expect(reportFailure(problem(), 'fallback', notify, t)).toBe(true)
    expect(notify.showError).not.toHaveBeenCalled()
    const [body, options] = notify.showConfirm.mock.calls[0]
    expect(body.props.refusal.violations).toEqual([VIOLATION])
    expect(options).toMatchObject({ title: 'cabf.refused.title', cancelText: null })
  })

  it('keeps the message or the fallback for any other failure', () => {
    const notify = { showError: vi.fn(), showConfirm: vi.fn() }
    expect(reportFailure(new Error('CA offline'), 'fallback', notify, t)).toBe(false)
    expect(notify.showError).toHaveBeenCalledWith('CA offline')
    reportFailure({}, 'fallback', notify, t)
    expect(notify.showError).toHaveBeenLastCalledWith('fallback')
    expect(notify.showConfirm).not.toHaveBeenCalled()
  })
})

describe('findingText', () => {
  it('drops the code pkilint puts before its text, and a text that is only the code', () => {
    expect(findingText({ code: 'cabf.serverauth.x', message: 'cabf.serverauth.x: Validity too short' })).toBe('Validity too short')
    expect(findingText({ code: 'cabf.serverauth.y', message: 'cabf.serverauth.y' })).toBe('')
    expect(findingText({ code: 'cabf.caa', message: 'www.example.com: CAA forbids' })).toBe('www.example.com: CAA forbids')
  })
})
