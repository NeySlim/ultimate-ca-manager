/**
 * The pure rules of the PKI setup assistant: which roots and issuing CAs it may reuse, which
 * pointers a PATCH turns on (never off), how the issuing CA's certificate reads at the check, and
 * when a subject is refused (a DN equal to the root's makes a self-issued certificate, RFC 5280 §6.1).
 */
import { describe, it, expect } from 'vitest'
import {
  POINTERS, cabfRoots, eligibleIssuing, eligibleRoots, pointerActive, pointerPatch, pointerReport, pointersElsewhere, subjectProblem,
} from '../pkiSetup'

const root = (over = {}) => ({
  id: 1, is_root: true, status: 'Active', has_private_key: true, created_at: '2026-01-01T00:00:00Z', ...over,
})
const BASE = 'http://pki.example'
const PUBLISHING = {
  cdp_enabled: true, cdp_url: `${BASE}/cdp/r.crl`, cdp_urls: [`${BASE}/cdp/r.crl`],
  ocsp_enabled: true, ocsp_url: `${BASE}/ocsp`, ocsp_urls: [`${BASE}/ocsp`],
  aia_ca_issuers_enabled: true, aia_ca_issuers_url: `${BASE}/ca/r.cer`, aia_ca_issuers_urls: [`${BASE}/ca/r.cer`],
}
const ALL = { cdp: true, ocsp: true, aia: true }

describe('eligibleRoots', () => {
  const list = [
    root({ id: 1, created_at: '2026-01-01T00:00:00Z' }),
    root({ id: 2, offline: true }),
    root({ id: 3, revoked: true, status: 'Revoked' }),
    root({ id: 4, pending: true, status: 'Pending' }),
    root({ id: 5, has_private_key: false }),
    root({ id: 6, status: 'Expired' }),
    root({ id: 7, cabf_mode: true }),
    root({ id: 8, has_private_key: false, uses_hsm: true, created_at: '2026-03-01T00:00:00Z' }),
    { id: 9, is_root: false, status: 'Active', has_private_key: true, parent_id: 1 },
  ]

  it('keeps a root able to sign now, HSM-held included, newest first', () => {
    expect(eligibleRoots(list).map((c) => c.id)).toEqual([8, 1])
  })

  it('lists a root in CA/Browser Forum mode apart, for the full form', () => {
    expect(cabfRoots(list).map((c) => c.id)).toEqual([7])
  })
})

describe('eligibleIssuing', () => {
  const list = [
    root({ id: 1 }),
    { id: 10, parent_id: 1, status: 'Active', has_private_key: true, created_at: '2026-01-02T00:00:00Z' },
    { id: 11, parent_id: 1, status: 'Active', has_private_key: true, created_at: '2026-02-02T00:00:00Z' },
    { id: 12, parent_id: 1, status: 'Expired', has_private_key: true },
    { id: 13, parent_id: 1, status: 'Active', offline: true, has_private_key: true },
    { id: 14, parent_id: 2, status: 'Active', has_private_key: true },
  ]

  it('keeps the children of the root able to sign now, newest first', () => {
    expect(eligibleIssuing(list, 1).map((c) => c.id)).toEqual([11, 10])
  })

  it('answers nothing without a root', () => {
    expect(eligibleIssuing(list, null)).toEqual([])
  })
})

describe('pointerPatch', () => {
  it('turns on a pointer whose flag is off', () => {
    expect(pointerPatch({ ...PUBLISHING, ocsp_enabled: false }, ALL)).toEqual({ ocsp_enabled: true })
  })

  it('turns on a pointer whose URL is https, so the server writes it again', () => {
    expect(pointerPatch({ ...PUBLISHING, aia_ca_issuers_url: 'https://x/ca/r.cer' }, ALL)).toEqual({ aia_ca_issuers_enabled: true })
  })

  it('turns on a pointer whose URL is empty', () => {
    expect(pointerPatch({ ...PUBLISHING, cdp_url: '', cdp_urls: [] }, ALL)).toEqual({ cdp_enabled: true })
  })

  it('leaves an active custom http URL alone', () => {
    expect(pointerPatch({ ...PUBLISHING, ocsp_url: 'http://custom/ocsp', ocsp_urls: ['http://custom/ocsp'] }, ALL)).toEqual({})
  })

  it('never sends false, even for a pointer not wanted', () => {
    const patch = pointerPatch({ cdp_enabled: true, cdp_url: `${BASE}/c.crl` }, { cdp: false, ocsp: false, aia: true })
    expect(patch).toEqual({ aia_ca_issuers_enabled: true })
    expect(Object.values(pointerPatch({}, ALL)).every((v) => v === true)).toBe(true)
    expect(Object.values(pointerPatch(PUBLISHING, { cdp: false, ocsp: false, aia: false }))).toEqual([])
  })

  it('reads active from the flag and an http primary URL', () => {
    expect(pointerActive(PUBLISHING, 'ocsp')).toBe(true)
    expect(pointerActive({ ...PUBLISHING, ocsp_enabled: false }, 'ocsp')).toBe(false)
    expect(POINTERS).toEqual(['cdp', 'ocsp', 'aia'])
  })
})

describe('pointersElsewhere', () => {
  it('names the active pointers published under another address', () => {
    expect(pointersElsewhere(PUBLISHING, 'http://pki.new.example')).toEqual(['cdp', 'ocsp', 'aia'])
    expect(pointersElsewhere({ ...PUBLISHING, ocsp_url: 'http://pki.new.example/ocsp' }, 'http://pki.new.example/')).toEqual(['cdp', 'aia'])
    // A host that only starts like the address is another address
    expect(pointersElsewhere(PUBLISHING, 'http://pki.ex')).toEqual(['cdp', 'ocsp', 'aia'])
  })

  it('names an inactive pointer the setup turns on when its kept http URL is elsewhere', () => {
    const off = { ...PUBLISHING, cdp_enabled: false, ocsp_enabled: false, aia_ca_issuers_enabled: false }
    expect(pointersElsewhere(off, 'http://other', { cdp: true })).toEqual(['cdp'])
    // An https URL is written again by the server under the address
    expect(pointersElsewhere({ ...off, cdp_url: 'https://old.example/r.crl', cdp_urls: [] }, 'http://other', ALL)).toEqual(['ocsp', 'aia'])
  })

  it('names none under the same address, for an inactive pointer left off, or without an address', () => {
    expect(pointersElsewhere(PUBLISHING, `${BASE}/`)).toEqual([])
    expect(pointersElsewhere({ ...PUBLISHING, cdp_enabled: false, ocsp_enabled: false, aia_ca_issuers_enabled: false }, 'http://other')).toEqual([])
    expect(pointersElsewhere(PUBLISHING, '')).toEqual([])
  })
})

describe('pointerReport', () => {
  const issuing = (ext) => ({ extensions: ext })
  const byPointer = (rows) => Object.fromEntries(rows.map((r) => [r.pointer, r]))

  it('reads the URLs in the certificate: present', () => {
    const rows = byPointer(pointerReport(PUBLISHING, issuing({
      crl_distribution_points: { urls: [`${BASE}/cdp/r.crl`] },
      authority_info_access: { ocsp: [`${BASE}/ocsp`], ca_issuers: [`${BASE}/ca/r.cer`] },
    }), ALL))
    expect(rows.cdp).toMatchObject({ state: 'present', urls: [`${BASE}/cdp/r.crl`] })
    expect(rows.ocsp).toMatchObject({ state: 'present', urls: [`${BASE}/ocsp`] })
    expect(rows.aia).toMatchObject({ state: 'present', urls: [`${BASE}/ca/r.cer`] })
  })

  it('says missing when absent while the root publishes it today', () => {
    const rows = byPointer(pointerReport(PUBLISHING, issuing({ crl_distribution_points: { urls: [`${BASE}/cdp/r.crl`] } }), { cdp: true, ocsp: false, aia: false }))
    expect(rows.ocsp.state).toBe('missing')
    expect(rows.aia.state).toBe('missing')
  })

  it('says not requested when absent, not asked and not published', () => {
    const rows = byPointer(pointerReport({ ...PUBLISHING, ocsp_enabled: false }, issuing({}), { cdp: true, ocsp: false, aia: true }))
    expect(rows.ocsp.state).toBe('notRequested')
  })

  it('warns of an https URL, a TLS loop for the clients', () => {
    const rows = byPointer(pointerReport(PUBLISHING, issuing({ authority_info_access: { ocsp: ['https://pki.example/ocsp'] } }), ALL))
    expect(rows.ocsp).toMatchObject({ state: 'https', urls: ['https://pki.example/ocsp'] })
  })

  it('never says not requested for the CRL of a CA the assistant created', () => {
    const rows = byPointer(pointerReport({ ...PUBLISHING, cdp_enabled: false }, issuing({}), { cdp: false, ocsp: true, aia: true }, { createdRoot: true }))
    expect(rows.cdp.state).toBe('missing')
  })
})

describe('subjectProblem', () => {
  const R = { common_name: 'Root CA', organization: 'Acme', country: 'FR' }

  it('wants a name of 64 characters at most', () => {
    expect(subjectProblem({ commonName: '  ', organization: '', country: '' })).toBe('nameRequired')
    expect(subjectProblem({ commonName: 'x'.repeat(65), organization: '', country: '' })).toBe('nameTooLong')
  })

  it('wants two capital letters or nothing for the country', () => {
    expect(subjectProblem({ commonName: 'A', organization: '', country: 'fra' })).toBe('countryInvalid')
    expect(subjectProblem({ commonName: 'A', organization: '', country: 'fr' })).toBe('countryInvalid')
    expect(subjectProblem({ commonName: 'A', organization: '', country: '' })).toBeNull()
    expect(subjectProblem({ commonName: 'A', organization: '', country: 'FR' })).toBeNull()
  })

  it('refuses a DN equal to the root, compared as RFC 5280 §7.1 does', () => {
    expect(subjectProblem({ commonName: 'root  ca', organization: ' acme', country: 'FR' }, R)).toBe('sameAsRoot')
    expect(subjectProblem({ commonName: 'Issuing CA', organization: 'Acme', country: 'FR' }, R)).toBeNull()
  })

  it('accepts the same CN, O and C under a root that also carries OU, ST or L', () => {
    expect(subjectProblem({ commonName: 'Root CA', organization: 'Acme', country: 'FR' }, { ...R, organizational_unit: 'PKI' })).toBeNull()
    expect(subjectProblem({ commonName: 'Root CA', organization: 'Acme', country: 'FR' }, { ...R, locality: 'Paris' })).toBeNull()
  })
})
