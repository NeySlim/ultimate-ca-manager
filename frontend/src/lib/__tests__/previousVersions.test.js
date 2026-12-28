import { describe, it, expect } from 'vitest'
import { oldCertificateEffect, oldChoiceBody, oldChoiceOf, oldDaysValid, previousVersionState, revocationPlanned } from '../previousVersions'

const t = (key, o) => (o ? `${key}:${JSON.stringify(o)}` : key)
const E = 'previousVersions.effect.'
const S = 'previousVersions.state.'
const LATER = '2099-05-01T12:00:00Z'
const cert = (deployment) => ({ valid_to: LATER, old_certificate_default: { deployment } })
const said = (choice, c) => oldCertificateEffect(choice, t, c).split(':')[0]

describe('what becomes of the old certificate', () => {
  it('says a revocation only where the deployments can prove the replacement', () => {
    const after = { policy: 'after_deployment', days: 7 }
    expect(said(after, cert('ready'))).toBe(`${E}after_deployment`)
    expect(said(after, cert('no_deployment'))).toBe(`${E}no_deployment`)
    expect(said(after, cert('no_reload'))).toBe(`${E}no_reload`)
    expect(said(after, { ...cert('paused'), valid_to: '9999-12-31T23:59:59Z' })).toBe(`${E}paused`)
    expect(said(after)).toBe(`${E}after_deployment_any`)
  })

  it('says the other choices as they are, whatever is deployed', () => {
    for (const policy of ['keep', 'now', 'after_days']) {
      expect(said({ policy, days: 3 }, cert('no_deployment'))).toBe(`${E}${policy}`)
      expect(said({ policy, days: 3 })).toBe(`${E}${policy}_any`)
    }
    expect(said({ policy: 'keep' }, { ...cert('ready'), valid_to: '9999-12-31T23:59:59Z' })).toBe(`${E}keep_endless`)
  })

  it('reads and writes the choice, its days with after_days only', () => {
    expect(oldChoiceOf({ old_certificate: 'now' })).toEqual({ policy: 'now', days: 7 })
    expect(oldChoiceOf(undefined).policy).toBe('after_deployment')
    expect(oldChoiceBody({ policy: 'keep', days: 7 })).toEqual({ old_certificate: 'keep' })
    expect(oldChoiceBody({ policy: 'after_days', days: '14' })).toEqual({ old_certificate: 'after_days', old_certificate_days: 14 })
    expect(['1', 3650, '0', '3651', '', '1.5', null].map(oldDaysValid)).toEqual([true, true, false, false, false, false, false])
  })
})

describe('the state of a previous version', () => {
  const state = (v) => previousVersionState({ valid_to: LATER, ...v }, t).split(':')[0]
  it('says what happened, else what is planned', () => {
    expect(state({ revoked: true, revoke_reason: 'superseded', planned_revocation_at: LATER })).toBe(`${S}revoked`)
    expect(state({ revoked: true, revoke_reason: 'certificateHold' })).toBe(`${S}held`)
    expect(state({ valid_to: '2020-01-01T00:00:00Z', planned_revocation_at: LATER })).toBe(`${S}expired`)
    expect(state({ planned_revocation_at: LATER })).toBe(`${S}planned`)
    expect(state({ old_certificate_policy: 'after_deployment' })).toBe(`${S}waiting`)
    expect(state({ old_certificate_policy: 'keep' })).toBe(`${S}kept`)
  })
  it('is cancelled only while something is planned', () => {
    const planned = (v) => revocationPlanned({ valid_to: LATER, ...v })
    expect(planned({ planned_revocation_at: LATER })).toBe(true)
    expect(planned({ old_certificate_policy: 'after_deployment' })).toBe(true)
    expect(planned({ old_certificate_policy: 'keep' })).toBe(false)
    expect(planned({ revoked: true, planned_revocation_at: LATER })).toBe(false)
  })
})
