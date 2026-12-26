import { describe, it, expect } from 'vitest'
import { effectsOf, revocationEffect } from '../revocationEffect'

const CA = { refid: 'r', has_private_key: true, offline: false, cdp_enabled: true, ocsp_enabled: true }
const CERT = { caref: 'r', revocation_published: true, ocsp_answers_revocation: true }

describe('what a revocation reaches', () => {
  it('names the channels the issuing CA has on', () => {
    expect(revocationEffect(CERT, CA)).toBe('published')
    expect(revocationEffect(CERT, { ...CA, ocsp_enabled: false })).toBe('crl')
    expect(revocationEffect(CERT, { ...CA, cdp_enabled: false })).toBe('ocsp')
    expect(revocationEffect(CERT, { ...CA, cdp_enabled: false, ocsp_enabled: false })).toBe('local')
  })
  it('waits for the next CRL of an offline CA', () => {
    expect(revocationEffect(CERT, { ...CA, offline: true, has_private_key: false })).toBe('offline')
  })
  it('stays in UCM under a CA UCM does not sign for, unless an external CRL lists it', () => {
    const none = { ...CERT, revocation_published: false, ocsp_answers_revocation: false }
    expect(revocationEffect(none, { ...CA, has_private_key: false })).toBe('local')
    expect(revocationEffect({ ...none, revocation_published: true }, { ...CA, has_private_key: false })).toBe('crl')
  })
  it('never promises a CRL for a certificate without revocation information', () => {
    const short = { ...CERT, no_rev_avail: true, revocation_published: false }
    expect(revocationEffect(short, CA)).toBe('shortOcsp')
    expect(revocationEffect(short, { ...CA, ocsp_enabled: false })).toBe('shortLocal')
    expect(revocationEffect({ ...short, ocsp_answers_revocation: false }, CA)).toBe('shortLocal')
  })
  it('goes through the outside CA that issued it, a hold over ACME staying here', () => {
    expect(revocationEffect({ source: 'msca' }, null)).toBe('microsoft')
    expect(revocationEffect({ source: 'acme_client' }, null)).toBe('acme')
    expect(revocationEffect({ source: 'acme_client' }, null, 'certificateHold')).toBe('acmeHold')
  })
  it('reads a list row, which has no answer of the server, from its CA', () => {
    expect(revocationEffect({ caref: 'r' }, CA)).toBe('published')
    expect(revocationEffect({ caref: null }, null)).toBe('local')
    expect(revocationEffect({ caref: 'r' }, null)).toBe('unsure')
    expect(revocationEffect({ caref: 'r' }, { ...CA, has_private_key: false })).toBe('unsure')
  })
  it('says it is not sure when nothing tells who answers, never that no OCSP answer carries it', () => {
    const keyless = { ...CA, has_private_key: false }
    expect(revocationEffect({ caref: 'r', revocation_published: true }, keyless)).toBe('unsure')
    expect(revocationEffect({ caref: 'r', revocation_published: false }, keyless)).toBe('local')
    // Without revocation information, no OCSP answer is promised either
    expect(revocationEffect({ caref: 'r', no_rev_avail: true, revocation_published: false }, keyless)).toBe('shortLocal')
  })
  it('groups a selection, the largest group first', () => {
    const cas = new Map([['r', CA]])
    expect(effectsOf([{ caref: 'r', no_rev_avail: true }, { caref: 'r' }, { caref: 'r' }], cas))
      .toEqual([{ effect: 'published', count: 2 }, { effect: 'shortOcsp', count: 1 }])
  })
})
