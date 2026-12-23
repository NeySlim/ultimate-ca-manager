/** #474: what a duplicate of a CA carries into the creation form, and what it says it leaves out. */
import { describe, it, expect } from 'vitest'
import { duplicateCA, resolveDuplicateDigest, resolveDuplicateParent, resolveDuplicateHsm } from '../duplicateCertificate'

const keys = (notes) => notes.map((n) => n.key.split('.').pop())

// GET /api/v2/cas/<id> of an intermediate: RFC 4514 subject, most significant RDN last
const INTERMEDIATE = {
  id: 12, name: 'Services CA', descr: 'Services CA', common_name: 'Services CA', type: 'intermediate', is_root: false,
  parent_id: 3, issuer: 'O=Example,CN=Example Root', imported_from: 'generated',
  subject: 'C=FR,ST=Ile-de-France,L=Paris,O=Example,OU=PKI,1.2.840.113549.1.9.1=pki@example.test,CN=Services CA',
  key_type: 'EC-P384', key_algorithm: 'EC', key_size: 384,
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2030-12-31T00:00:00Z',
  serial_number: '01:02', ski: 'AA:BB', signature_algorithm: 'ecdsa-with-SHA512', hash_algorithm: 'SHA-512',
  path_length: 0, url_slug: 'services-ca',
  name_constraints_permitted: [{ type: 'dns', value: 'example.test' }, { type: 'uri', value: '.example.test' }],
  name_constraints_excluded: [{ type: 'ip', value: '10.0.0.0/8' }],
  signature_scheme: 'pkcs1v15', compliance_profile: 'anssi',
  policy_constraints_require: 1, policy_constraints_inhibit: null, inhibit_any_policy: 0,
  sia_enabled: true, sia_urls: ['http://repo.example.test/ca/'],
  cdp_enabled: true, cdp_url: 'http://pki.example.test/cdp/ref-12.crl',
  ocsp_enabled: true, ocsp_url: 'http://pki.example.test/ocsp',
  aia_ca_issuers_enabled: true, aia_ca_issuers_url: 'http://pki.example.test/ca.crt',
  cps_enabled: true, cps_uri: 'http://pki.example.test/cps', cps_oid: '1.3.6.1.4.1.32473.1.1',
  issuance_hidden: true, enforce_unique_subject: true,
  uses_hsm: false, has_private_key: true,
  extensions: {
    basic_constraints: { ca: true, path_length: 0 },
    key_usage: { usages: ['digitalSignature', 'keyCertSign', 'cRLSign'] },
    extended_key_usage: { usages: [{ name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }, { name: 'clientAuth', oid: '1.3.6.1.5.5.7.3.2' }] },
    subject_key_identifier: { value: 'AA:BB' },
    authority_key_identifier: { value: 'CC:DD' },
    certificate_policies: { policies: [{ oid: '1.3.6.1.4.1.32473.9' }] },
    other_extensions: [
      { oid: '2.5.29.36', name: 'policyConstraints', critical: true, value_hex: '3003800101', reserved: true },
      { oid: '2.5.29.54', name: 'inhibitAnyPolicy', critical: true, value_hex: '020100', reserved: true },
      { oid: '1.3.6.1.5.5.7.1.11', name: 'subjectInfoAccess', critical: false, value_hex: '3000', reserved: true },
    ],
  },
}

const ROOT = {
  id: 3, name: 'Example Root', common_name: 'Example Root', type: 'root', is_root: true, parent_id: null,
  subject: 'O=Example,CN=Example Root', issuer: 'O=Example,CN=Example Root', imported_from: 'generated',
  key_type: 'RSA-4096', key_algorithm: 'RSA', key_size: 4096, hash_algorithm: 'SHA-256', signature_scheme: 'pss',
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2045-12-27T00:00:00Z', path_length: null, url_slug: null,
  name_constraints_permitted: [], name_constraints_excluded: [], compliance_profile: null,
  extensions: {
    basic_constraints: { ca: true },
    key_usage: { usages: ['keyCertSign', 'cRLSign'] },
    certificate_policies: { policies: [{ oid: '2.5.29.32.0' }] },
  },
}

describe('duplicateCA', () => {
  it('carries the tag of the source itself, not the one it inherits (#499)', () => {
    expect(duplicateCA({ ...INTERMEDIATE, tag: 'Client A', effective_tag: 'Client A' }).initialData.tag).toBe('Client A')
    expect(duplicateCA({ ...INTERMEDIATE, tag: null, effective_tag: 'Client A', tag_inherited: true }).initialData.tag).toBe('')
  })

  it('leaves the common name empty and copies the rest of the subject', () => {
    const { initialData, notes } = duplicateCA(INTERMEDIATE)
    expect(initialData.subject).toEqual({ cn: '', organization: 'Example', organizational_unit: 'PKI', country: 'FR', state: 'Ile-de-France', locality: 'Paris' })
    // The API takes no e-mail in a CA's subject: said, not dropped silently
    expect(notes).toContainEqual({ key: 'cas.duplicate.notes.email', params: { value: 'pki@example.test' } })
    // An empty CN is the duplicate's rule, not a missing value of the source
    expect(keys(notes)).not.toContain('noCommonName')
  })

  it('keeps an intermediate under its parent, its key, duration, constraints and certificate profile', () => {
    const { initialData } = duplicateCA(INTERMEDIATE)
    expect(initialData).toMatchObject({
      type: 'intermediate', key: { keyAlgo: 'ECDSA', keySize: 'secp384r1' }, hsm: null,
      validity: { years: 5 }, pathLength: '0', namedUrls: true,
      ncPermitted: [{ type: 'dns', value: 'example.test' }], ncExcluded: [{ type: 'ip', value: '10.0.0.0/8' }],
      digest: 'sha512', signatureScheme: 'pkcs1v15', complianceProfile: 'anssi',
      keyUsage: ['digitalSignature', 'keyCertSign', 'cRLSign'], ekuServerAuth: true,
      carried: { policyConstraintsRequire: 1, inhibitAnyPolicy: 0, siaUrls: ['http://repo.example.test/ca/'] },
      ekuKept: ['1.3.6.1.5.5.7.3.2'],
      duplicate: { id: 12, name: 'Services CA', type: 'intermediate', parent_id: 3, parent_name: 'Example Root' },
    })
    expect(initialData.carried).not.toHaveProperty('policyConstraintsInhibit')
  })

  it('never copies the key, serial number, key identifiers, signature or dates', () => {
    const { initialData } = duplicateCA(INTERMEDIATE)
    // The form's fields, the notes aside (they name the CDP URL that is not copied)
    const text = JSON.stringify({ ...initialData, duplicate: { ...initialData.duplicate, notes: [] } })
    for (const value of ['01:02', 'AA:BB', 'CC:DD', '2026-01-01', '2030-12-31', 'ecdsa-with', 'ref-12']) expect(text).not.toContain(value)
    expect(initialData.subject.cn).toBe('')
  })

  it('lists the settings the creation does not take: CDP, OCSP, AIA, CPS, unique subject, issuance pickers', () => {
    const { notes } = duplicateCA(INTERMEDIATE)
    expect(notes).toEqual(expect.arrayContaining([
      { key: 'cas.duplicate.notes.cdp', params: { url: 'http://pki.example.test/cdp/ref-12.crl' } },
      { key: 'cas.duplicate.notes.ocsp', params: { url: 'http://pki.example.test/ocsp' } },
      { key: 'cas.duplicate.notes.aia', params: { url: 'http://pki.example.test/ca.crt' } },
      { key: 'cas.duplicate.notes.cps', params: { oid: '1.3.6.1.4.1.32473.1.1', uri: 'http://pki.example.test/cps' } },
      { key: 'cas.duplicate.notes.uniqueSubject' },
      { key: 'cas.duplicate.notes.issuanceHidden' },
      { key: 'cas.duplicate.notes.nameConstraintPermitted', params: { type: 'uri', value: '.example.test' } },
    ]))
    // The parent sets an intermediate's policies again, and the policy settings carried rebuild their
    // extensions: neither is a loss
    expect(keys(notes)).not.toContain('extensions')
    // clientAuth goes with serverAuth: an intermediate's EKU is never narrowed to serverAuth
    expect(keys(notes)).not.toContain('eku')
  })

  it('a root: no parent, its preset duration, its PSS scheme, no profile, the policies of its certificate said', () => {
    const { initialData, notes } = duplicateCA(ROOT)
    expect(initialData).toMatchObject({
      type: 'root', key: { keyAlgo: 'RSA', keySize: '4096' }, validity: { years: 20 }, pathLength: '',
      namedUrls: false, digest: 'auto', signatureScheme: 'pss', complianceProfile: '', keyUsage: ['keyCertSign', 'cRLSign'],
      ekuServerAuth: false, carried: {}, duplicate: { type: 'root', parent_id: null },
    })
    expect(notes).toContainEqual({ key: 'certificates.duplicate.notes.extensions', params: { list: 'certificatePolicies' } })
    expect(keys(notes)).not.toContain('cdp')
  })

  it('a duration outside the presets is kept in days, past 50 years too (#497)', () => {
    expect(duplicateCA({ ...ROOT, valid_to: '2026-07-20T00:00:00Z' }).initialData.validity).toEqual({ days: 200 })
    const { initialData, notes } = duplicateCA({ ...ROOT, valid_to: '2086-01-01T00:00:00Z' })
    expect(initialData.validity).toEqual({ days: 21915 })
    expect(keys(notes)).not.toContain('validity')
  })

  it('a CA without expiry is duplicated without expiry (#497)', () => {
    expect(duplicateCA({ ...ROOT, valid_to: '9999-12-31T23:59:59Z' }).initialData.validity).toEqual({ noExpiry: true })
  })

  it('an extension of the certificate that no setting carries is said', () => {
    const ext = { ...INTERMEDIATE.extensions, other_extensions: [
      ...INTERMEDIATE.extensions.other_extensions, { oid: '1.3.6.1.4.1.32473.1', name: null, critical: false, value_hex: '0500' },
    ] }
    const { notes } = duplicateCA({ ...INTERMEDIATE, inhibit_any_policy: null, extensions: ext })
    expect(notes).toContainEqual({ key: 'certificates.duplicate.notes.extensions', params: { list: 'inhibitAnyPolicy, 1.3.6.1.4.1.32473.1' } })
  })

  it('a CA created from an external request is duplicated as one', () => {
    const { initialData, notes } = duplicateCA({ ...INTERMEDIATE, imported_from: 'external_csr', parent_id: null })
    expect(initialData.type).toBe('external')
    // The external signer decides those: nothing is carried that the API would not use
    expect(initialData.carried).toEqual({})
    expect(keys(notes)).toContain('policies')
  })

  it('an HSM key is generated anew on the same provider, a key outside the form is said', () => {
    const hsm = duplicateCA({ ...ROOT, uses_hsm: true, hsm_provider_id: 4, hsm_provider_name: 'Token', key_type: 'EC-P256' })
    expect(hsm.initialData.hsm).toEqual({ provider_id: 4, provider_name: 'Token', algorithm: 'EC-P256' })
    const odd = duplicateCA({ ...ROOT, key_type: 'RSA 8192', key_algorithm: 'RSA', key_size: 8192 })
    expect(odd.initialData.key).toBeNull()
    expect(keys(odd.notes)).toContain('key')
  })

  it('revoked, expired or keyless: the settings are still duplicated', () => {
    const { initialData } = duplicateCA({ ...INTERMEDIATE, revoked: true, status: 'Revoked', has_private_key: false, certificate_only: true })
    expect(initialData.type).toBe('intermediate')
    expect(initialData.key).toEqual({ keyAlgo: 'ECDSA', keySize: 'secp384r1' })
  })
})

describe('a duplicate of an imported CA', () => {
  // Import fills no path length nor name constraint columns: the certificate holds them
  const IMPORTED = {
    ...INTERMEDIATE, imported_from: 'import', path_length: null, name_constraints_permitted: null, name_constraints_excluded: [],
    extensions: {
      ...INTERMEDIATE.extensions,
      basic_constraints: { ca: true, path_length: 0 },
      name_constraints: {
        critical: true, permitted: ['example.test', '.example.test', 'http://x'], excluded: ['10.0.0.0/8'],
        permitted_names: [{ type: 'dns', value: 'example.test' }, { type: 'dns', value: '.example.test' }, { type: 'uri', value: '.example.test' }],
        excluded_names: [{ type: 'ip', value: '10.0.0.0/8' }, { type: 'email', value: '.mail.example.test' }],
      },
    },
  }

  it('takes the path length and the name constraints from its certificate', () => {
    const { initialData, notes } = duplicateCA(IMPORTED)
    expect(initialData.pathLength).toBe('0')
    expect(initialData.ncPermitted).toEqual([{ type: 'dns', value: 'example.test' }])
    expect(initialData.ncExcluded).toEqual([{ type: 'ip', value: '10.0.0.0/8' }, { type: 'email', value: '.mail.example.test' }])
    // What create_ca refuses (a dNSName with a leading dot, a URI) is said, not sent
    expect(notes).toEqual(expect.arrayContaining([
      { key: 'cas.duplicate.notes.nameConstraintPermitted', params: { type: 'dns', value: '.example.test' } },
      { key: 'cas.duplicate.notes.nameConstraintPermitted', params: { type: 'uri', value: '.example.test' } },
    ]))
  })

  it('a column set at creation stands over the certificate', () => {
    const { initialData } = duplicateCA({ ...IMPORTED, path_length: 2, name_constraints_permitted: [{ type: 'dns', value: 'b.test' }] })
    expect(initialData.pathLength).toBe('2')
    expect(initialData.ncPermitted).toEqual([{ type: 'dns', value: 'b.test' }])
  })

  it('keeps the first 32 constraints of a list, as create_ca takes, and says the rest and their list', () => {
    const rows = Array.from({ length: 34 }, (_, i) => ({ type: 'dns', value: `n${i}.example.test` }))
    const { initialData, notes } = duplicateCA({ ...IMPORTED, name_constraints_permitted: rows, name_constraints_excluded: rows.slice(0, 32) })
    expect(initialData.ncPermitted).toEqual(rows.slice(0, 32))
    expect(initialData.ncExcluded).toEqual(rows.slice(0, 32))
    expect(notes).toContainEqual({ key: 'cas.duplicate.notes.nameConstraintsTooManyPermitted',
      params: { list: 'dns: n32.example.test, dns: n33.example.test', max: 32 } })
    expect(notes.filter((n) => /nameConstraintsTooMany/.test(n.key))).toHaveLength(1)
  })

  it('an excluded constraint left out is said as excluded: the new CA may issue more than the source', () => {
    const rows = Array.from({ length: 33 }, (_, i) => ({ type: 'dns', value: `n${i}.example.test` }))
    const { notes } = duplicateCA({ ...IMPORTED, name_constraints_permitted: rows.slice(0, 1),
      name_constraints_excluded: [...rows, { type: 'uri', value: 'http://x' }] })
    expect(notes).toContainEqual({ key: 'cas.duplicate.notes.nameConstraintsTooManyExcluded',
      params: { list: 'dns: n32.example.test', max: 32 } })
    expect(notes).toContainEqual({ key: 'cas.duplicate.notes.nameConstraintExcluded', params: { type: 'uri', value: 'http://x' } })
    expect(notes.filter((n) => /Permitted$/.test(n.key))).toHaveLength(0)
  })

  it('no path length anywhere stays empty', () => {
    const { initialData } = duplicateCA({ ...IMPORTED, extensions: { ...IMPORTED.extensions, basic_constraints: { ca: true, path_length: null } } })
    expect(initialData.pathLength).toBe('')
  })
})

describe('the extended key usages of an intermediate', () => {
  const withEku = (...oids) => ({ ...INTERMEDIATE, extensions: { ...INTERMEDIATE.extensions,
    extended_key_usage: { usages: oids.map((oid) => ({ name: oid, oid })) } } })

  it('are carried whole, serverAuth through its box and the others as they are', () => {
    const { initialData, notes } = duplicateCA(withEku('1.3.6.1.5.5.7.3.2', '1.3.6.1.5.5.7.3.9'))
    expect(initialData.ekuServerAuth).toBe(false)
    expect(initialData.ekuKept).toEqual(['1.3.6.1.5.5.7.3.2', '1.3.6.1.5.5.7.3.9'])
    expect(keys(notes)).not.toContain('eku')
  })

  it('one the creation refuses: none is set, serverAuth is not ticked alone, and the notice says why', () => {
    const { initialData, notes } = duplicateCA(withEku('1.3.6.1.5.5.7.3.1', '2.5.29.37.0'))
    expect(initialData.ekuServerAuth).toBe(false)
    expect(initialData.ekuKept).toEqual([])
    expect(notes).toContainEqual({ key: 'cas.duplicate.notes.ekuRefused', params: { list: '1.3.6.1.5.5.7.3.1, 2.5.29.37.0', refused: '2.5.29.37.0' } })
  })

  it('more than the creation takes: none is set and the notice says why', () => {
    const many = Array.from({ length: 17 }, (_, i) => `1.3.6.1.4.1.32473.${i + 1}`)
    const { initialData, notes } = duplicateCA(withEku('1.3.6.1.5.5.7.3.1', ...many))
    expect(initialData.ekuServerAuth).toBe(false)
    expect(initialData.ekuKept).toEqual([])
    expect(notes).toContainEqual({ key: 'cas.duplicate.notes.ekuTooMany', params: { count: 18, max: 16 } })
  })

  it('a root takes none: they are said', () => {
    const { initialData, notes } = duplicateCA({ ...ROOT, extensions: { ...ROOT.extensions,
      extended_key_usage: { usages: [{ name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }] } } })
    expect(initialData.ekuKept).toEqual([])
    expect(notes).toContainEqual({ key: 'cas.duplicate.notes.eku', params: { list: 'serverAuth' } })
  })
})

describe('the digest of a duplicate', () => {
  const dupOf = (ca) => duplicateCA(ca).initialData

  it('is auto when the key gives it, explicit otherwise', () => {
    expect(resolveDuplicateDigest(dupOf(INTERMEDIATE), 'RSA-4096')).toBe('sha512')
    expect(resolveDuplicateDigest(dupOf({ ...INTERMEDIATE, hash_algorithm: 'SHA-384' }), 'RSA-4096')).toBe('auto')
  })

  it('a key that takes no digest: auto when the parent gives the same one', () => {
    const mldsa = { ...INTERMEDIATE, key_type: 'ML-DSA-65', key_algorithm: 'ML-DSA', key_size: null, hash_algorithm: 'SHA-256', signature_algorithm: 'sha256WithRSAEncryption' }
    expect(resolveDuplicateDigest(dupOf(mldsa), 'RSA-2048')).toBe('auto')
    expect(resolveDuplicateDigest(dupOf(mldsa), 'EC-P384')).toBe('sha256')
  })

  it('auto under a parent is the stronger of the parent key\'s digest and the key\'s own', () => {
    const p256 = { ...INTERMEDIATE, key_type: 'EC-P256', key_algorithm: 'EC', key_size: 256, hash_algorithm: 'SHA-384', signature_algorithm: 'ecdsa-with-SHA384' }
    expect(resolveDuplicateDigest(dupOf(p256), 'EC-P384')).toBe('auto')
    expect(resolveDuplicateDigest(dupOf({ ...p256, hash_algorithm: 'SHA-256', signature_algorithm: 'ecdsa-with-SHA256' }), 'EC-P384')).toBe('sha256')
    expect(resolveDuplicateDigest(dupOf(p256), 'RSA-2048')).toBe('sha384')
  })

  it('a key that takes no digest under a parent of unknown key stays on auto', () => {
    const mldsa = { ...INTERMEDIATE, key_type: 'ML-DSA-65', key_algorithm: 'ML-DSA', key_size: null, hash_algorithm: 'SHA-384', signature_algorithm: 'ecdsa-with-SHA384' }
    expect(resolveDuplicateDigest(dupOf(mldsa), undefined)).toBe('auto')
    const ed = { ...mldsa, key_type: 'Ed25519', key_algorithm: 'Ed25519' }
    expect(resolveDuplicateDigest(dupOf(ed), undefined)).toBe('auto')
  })

  it('a key that takes no digest under a parent key outside the registry: the server signs SHA-256', () => {
    const mldsa = { ...INTERMEDIATE, key_type: 'ML-DSA-65', key_algorithm: 'ML-DSA', key_size: null, hash_algorithm: 'SHA-384', signature_algorithm: 'sha384WithRSAEncryption' }
    expect(resolveDuplicateDigest(dupOf(mldsa), 'RSA-8192')).toBe('sha384')
    expect(resolveDuplicateDigest(dupOf({ ...mldsa, hash_algorithm: 'SHA-256', signature_algorithm: 'sha256WithRSAEncryption' }), 'RSA-8192')).toBe('auto')
  })

  it('a SHA-3 digest the form does not offer is said, and auto applies', () => {
    const { initialData, notes } = duplicateCA({ ...ROOT, hash_algorithm: 'SHA3-384', signature_algorithm: 'rsassa-pkcs1v15-with-sha3-384' })
    expect(resolveDuplicateDigest(initialData, null)).toBe('auto')
    expect(notes).toContainEqual({ key: 'cas.duplicate.notes.digest', params: { name: 'SHA3-384' } })
  })
})

describe('resolving the parent and the HSM provider once the lists are loaded', () => {
  const dup = duplicateCA(INTERMEDIATE).initialData.duplicate
  const usable = { id: 3, name: 'Example Root', has_private_key: true, status: 'Active' }

  it('keeps the parent when it can still sign', () => {
    expect(resolveDuplicateParent(dup, [usable])).toEqual({ parentId: '3' })
  })

  it('leaves the parent empty, and says so, when it is gone, cannot sign or is out of reach', () => {
    const gone = { parentId: null, note: { key: 'cas.duplicate.notes.parent', params: { name: 'Example Root' } } }
    expect(resolveDuplicateParent(dup, [])).toEqual(gone)
    expect(resolveDuplicateParent(dup, [{ ...usable, revoked: true }])).toEqual(gone)
    expect(resolveDuplicateParent(dup, [{ ...usable, has_private_key: false }])).toEqual(gone)
    expect(resolveDuplicateParent(dup, [{ ...usable, offline: true }])).toEqual(gone)
    expect(resolveDuplicateParent(dup, [{ ...usable, revoked_in_chain: true }])).toEqual(gone)
    // An expired parent would sign a certificate already past its end
    expect(resolveDuplicateParent(dup, [{ ...usable, status: 'Expired' }])).toEqual(gone)
    expect(resolveDuplicateParent(dup, [{ ...usable, valid_to: '2020-01-01T00:00:00Z' }])).toEqual(gone)
    expect(resolveDuplicateParent(dup, [{ ...usable, valid_to: '2999-01-01T00:00:00Z' }])).toEqual({ parentId: '3' })
  })

  it('a root takes no parent', () => {
    expect(resolveDuplicateParent(duplicateCA(ROOT).initialData.duplicate, [usable])).toEqual({ parentId: null })
  })

  it('an HSM provider still connected is kept, otherwise the key is local and the notice says why', () => {
    const hsm = { provider_id: 4, provider_name: 'Token', algorithm: 'EC-P256' }
    expect(resolveDuplicateHsm(hsm, [{ id: 4, enabled: true }])).toEqual({ providerId: '4', algorithm: 'EC-P256' })
    expect(resolveDuplicateHsm(hsm, [{ id: 5, enabled: true }]))
      .toEqual({ providerId: null, note: { key: 'cas.duplicate.notes.hsmProvider', params: { name: 'Token' } } })
  })

  it('a provider listed but not connected is kept: the form shows its state, never a silent local key', () => {
    const hsm = { provider_id: 4, provider_name: 'Token', algorithm: 'EC-P256' }
    for (const status of ['unknown', 'error']) {
      expect(resolveDuplicateHsm(hsm, [{ id: 4, enabled: false, status }])).toEqual({ providerId: '4', algorithm: 'EC-P256' })
    }
  })
})

// #474: a file read by POST /cas/prefill: no row settings, the parent named by the server or none
const IMPORTED_CA = {
  ...INTERMEDIATE, imported_from: 'manual', url_slug: null, compliance_profile: null,
  name_constraints_permitted: [], name_constraints_excluded: [], path_length: null,
  policy_constraints_require: null, inhibit_any_policy: null, sia_enabled: false, sia_urls: [],
  cdp_enabled: false, ocsp_enabled: false, aia_ca_issuers_enabled: false, cps_enabled: false,
  issuance_hidden: false, enforce_unique_subject: false,
  extensions: { ...INTERMEDIATE.extensions, name_constraints: { permitted_names: [{ type: 'dns', value: 'example.test' }] } },
}
const FILE = { name: 'issuing.pem', count: 1 }

describe('duplicateCA from a file', () => {
  it('leaves the common name empty and gives the prefill of the stored CA it was read from', () => {
    const stored = duplicateCA(IMPORTED_CA)
    const read = duplicateCA({ ...IMPORTED_CA, id: null, refid: null }, { file: FILE })
    expect(read.initialData.subject.cn).toBe('')
    const { duplicate: a, complianceProfile: pa, ...storedForm } = stored.initialData
    const { duplicate: b, complianceProfile: pb, ...fileForm } = read.initialData
    expect(fileForm).toEqual(storedForm)
    expect(b).toEqual({ ...a, id: null, file: 'issuing.pem' })
    // A file carries no compliance profile: the form's default, not « none »
    expect([pa, pb]).toEqual(['', null])
    expect(keys(read.notes)).not.toContain('profile')
  })

  it('keeps the parent the server named by the AKI while it can sign, else says it as a file\'s', () => {
    const { initialData } = duplicateCA(IMPORTED_CA, { file: FILE })
    const usable = { id: 3, name: 'Example Root', has_private_key: true, status: 'Active', type: 'root' }
    expect(resolveDuplicateParent(initialData.duplicate, [usable])).toEqual({ parentId: '3' })
    const none = duplicateCA({ ...IMPORTED_CA, parent_id: null }, { file: FILE }).initialData
    expect(resolveDuplicateParent(none.duplicate, [usable])).toEqual({
      parentId: null, note: { key: 'cas.duplicate.notes.parentFromFile', params: { name: 'Example Root' } },
    })
  })

  it('says that only the first of several certificates is read', () => {
    const { notes } = duplicateCA(IMPORTED_CA, { file: { name: 'chain.pem', count: 2 } })
    expect(notes[0]).toEqual({ key: 'certificates.duplicate.notes.firstOfMany', params: { count: 1 } })
  })
})
