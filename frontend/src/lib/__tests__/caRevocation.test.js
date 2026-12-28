import { describe, it, expect, vi } from 'vitest'
import { reportCaRevocation } from '../caRevocation'

const t = (key) => key
const report = (data) => {
  const said = { showSuccess: vi.fn(), showWarning: vi.fn() }
  reportCaRevocation({ data }, 'done', { t, ...said })
  return { success: said.showSuccess.mock.calls.flat(), warnings: said.showWarning.mock.calls.map(([message]) => message) }
}

describe('reportCaRevocation', () => {
  it('names the cause instead of a success, and keeps what concerns the other certificates of the key', () => {
    const { success, warnings } = report({
      revocation_publication: { status: 'pending', cause: 'ca_offline' }, warnings: ['parent', 'other'],
      warning_codes: ['parent_crl_not_regenerated', 'other_crl_not_regenerated'],
      key_certificates: { still_valid: [{}] },
    })
    expect(success).toEqual([])
    expect(warnings).toHaveLength(1)  // one message: raised apart, only the last would be read
    const lines = warnings[0].split('\n')
    expect(lines[0]).toContain('revocation.publication.todo.ca_offline')
    expect(lines.slice(1)).toEqual(['cas.revokeWarnings.other_crl_not_regenerated', 'cas.keyCerts.left'])
  })

  it('says a success and the warnings once clients learn it', () => {
    expect(report({ revocation_publication: { status: 'published' }, warning_codes: ['parent_cdp_disabled'] }))
      .toEqual({ success: ['done'], warnings: ['cas.revokeWarnings.parent_cdp_disabled'] })
  })
})
