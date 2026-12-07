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

/** A finding of pkilint: lint.py writes its message as the code, then ": " and pkilint's text if any. */
export const isPkilintFinding = ({ code, message }) => {
  const text = String(message || '')
  return Boolean(code) && (text === code || text.startsWith(`${code}: `))
}

const holes = (text) => [...String(text).matchAll(/{{(\w+)}}/g)].map((m) => m[1])

/** The wording of a code of UCM in the interface's language, else null (unknown code, a value missing). */
function codeWording({ code, params }, t) {
  if (!String(code || '').startsWith('cabf.')) return null
  const values = params || {}
  const key = `cabf.codes.${code.slice(5)}${values.variant ? `_${values.variant}` : ''}`
  const raw = t(key, { skipInterpolation: true })
  if (!raw || raw === key || holes(raw).some((name) => values[name] === undefined)) return null
  return t(key, values)
}

// pkilint: "Validity period of 1825 days, 0:15:01 is below minimum value of relativedelta(days=+2922)"
const PKILINT_VALIDITY = /^Validity period of (?:(\d+) days?, )?[\d:.]+ (is below minimum|exceeds maximum) value of (.+)$/

function validityWording(code, text, t) {
  const found = PKILINT_VALIDITY.exec(text)
  if (!found) return null
  const days = Number(found[1] || 0)
  const limit = (/days=\+?(\d+)/.exec(found[3]) || /^(\d+) day/.exec(found[3]) || [])[1]
  if (code.endsWith('root_validity_period_too_short')) return t('cabf.pkilint.root_validity_too_short', { days })
  if (code.endsWith('root_validity_period_too_long')) return t('cabf.pkilint.root_validity_too_long', { days })
  if (!limit) return null
  const below = found[2] === 'is below minimum'
  return t(below ? 'cabf.pkilint.validity_too_short' : 'cabf.pkilint.validity_too_long', { days, limit: Number(limit) })
}

/**
 * The sentence shown for a violation or finding, never its code alone: a code of UCM worded in the
 * interface's language (the server's English message for a code it does not know), a finding of
 * pkilint named as such with its text, else a phrase made from the code.
 */
export function findingLabel(finding, t) {
  if (isPkilintFinding(finding)) {
    const text = findingText(finding)
    const shown = validityWording(finding.code, text, t) || text
      || finding.code.split('.').pop().replace(/_/g, ' ')
    return t('cabf.pkilint.finding', { text: shown })
  }
  return codeWording(finding, t) || finding.message || String(finding.code || '').split('.').pop().replace(/_/g, ' ')
}

/** "BR 6.3.2"; a requirement of UCM itself (section "-") has none. */
export const brSection = (section) => (section && section !== '-' ? `BR ${section}` : '')
