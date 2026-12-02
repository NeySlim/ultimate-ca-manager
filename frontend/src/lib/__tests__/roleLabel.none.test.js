/** The « No access » built-in role (#464) is named in the language, as the other built-in roles. */
import { describe, it, expect } from 'vitest'
import { roleLabel, roleInSentence } from '../roleLabel'

const t = (key) => ({ 'common.noAccess': 'No access', 'common.viewer': 'Viewer' }[key] || key)

describe('roleLabel', () => {
  it('names the none role', () => {
    expect(roleLabel(t, 'none')).toBe('No access')
    expect(roleInSentence(t, 'none', 'en')).toBe('no access')
  })
})
