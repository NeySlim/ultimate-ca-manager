/**
 * The CA/Browser Forum mode of a CA (#483): its validation types, and its refusals, the problem
 * urn:ucm:problem:cabf-refused whose details.violations each name a BR section, a code and a text.
 */
export const CABF_PROBLEM = 'urn:ucm:problem:cabf-refused'
export const VALIDATION_TYPES = ['dv', 'ov', 'iv', 'ev']

const listed = (list) => (Array.isArray(list) ? list.filter((v) => v && (v.message || v.code)) : [])

function fromProblem(problem) {
  if (problem?.type !== CABF_PROBLEM) return null
  const violations = listed(problem.details?.violations)
  return violations.length ? { brVersion: problem.details?.br_version || '', violations } : null
}

/** The refusal an API error (its problem body) or an approval result (issue_refusal) carries, else null. */
export function cabfRefusalOf(source) {
  const body = source?.data
  return fromProblem(body) || fromProblem(body?.issue_refusal)
}

/** The text of a violation or finding without the code pkilint puts first ("code: text"); '' when it is only the code. */
export function findingText({ code, message }) {
  const text = String(message || '')
  if (code && text === code) return ''
  return code && text.startsWith(`${code}: `) ? text.slice(code.length + 2) : text
}

/** "BR 6.3.2"; a requirement of UCM itself (section "-") has none. */
export const brSection = (section) => (section && section !== '-' ? `BR ${section}` : '')
