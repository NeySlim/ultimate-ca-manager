/** #474: what a duplicate and a template seeded from a certificate carry over, and what they say they leave out. */
import { describe, it, expect } from 'vitest'
import {
  duplicateCertificate, isCaCertificate, parseSubject, resolveDuplicateCa, resolveDuplicateTemplate,
  templateSeedFromCertificate, templateTypeFor, uniqueTemplateName,
} from '../duplicateCertificate'

const keys = (notes) => notes.map((n) => n.key.split('.').pop())

const CERT = {
  id: 42, cn: 'web.example.test', common_name: 'web.example.test', caref: 'ab12cd34', issuer_name: 'Services CA',
  template_id: 7, cert_type: 'server_cert', source: 'manual', ocsp_must_staple: false,
  // pyca's rfc4514_string: most significant RDN last
  subject: 'C=FR,ST=Ile-de-France,L=Paris,O=Example\\, Inc.,OU=Web,OU=Ops,1.2.840.113549.1.9.1=ops@example.test,CN=web.example.test',
  key_type: 'EC secp384r1', key_algorithm: 'EC', key_size: 384,
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-04-01T00:00:00Z',
  extensions: {
    basic_constraints: { ca: false },
    key_usage: { usages: ['digitalSignature', 'keyAgreement'] },
    extended_key_usage: { usages: [
      { name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }, { name: 'clientAuth', oid: '1.3.6.1.5.5.7.3.2' },
      { name: 'timeStamping', oid: '1.3.6.1.5.5.7.3.8' },
    ] },
    subject_alt_names: { entries: [
      { type: 'DNS', value: 'web.example.test' }, { type: 'IP', value: '192.0.2.10' },
      { type: 'UPN', value: 'svc@example.test' }, { type: 'DirName', value: 'CN=x' },
    ] },
    subject_key_identifier: { value: 'AA:BB' },
    authority_info_access: { ocsp: ['http://ocsp.example.test'] },
    crl_distribution_points: { urls: ['http://crl.example.test'] },
    signed_certificate_timestamps: { present: true },
    certificate_policies: { policies: [
      { oid: '1.3.6.1.4.1.32473.9', qualifiers: [{ type: 'CPS', value: 'http://cps' }] },
      { oid: '0.4.0.194112.1.4' },
    ] },
    other_extensions: [
      { oid: '1.3.6.1.5.5.7.1.24', name: 'TLSFeature', critical: false, value_hex: '3003020105', reserved: true },
      { oid: '1.3.6.1.4.1.32473.1', name: null, critical: true, value_hex: '0500', reserved: false },
      { oid: '1.3.6.1.4.1.311.21.10', name: 'msApplicationPolicies', critical: false, value_hex: '3000', reserved: false },
      { oid: '1.3.6.1.4.1.311.25.2', name: 'ntdsCaSecurityExt', critical: false, value_hex: '3000', reserved: true },
      { oid: '1.3.6.1.5.5.7.1.99', name: 'futureUcm', critical: false, value_hex: '0500', reserved: true },
    ],
  },
}

describe('parseSubject', () => {
  it('splits RDNs and multi-valued RDNs on unescaped separators, decoding escapes', () => {
    expect(parseSubject('CN=a\\,b+2.5.4.5=1,O=\\C3\\A9t\\C3\\A9')).toEqual([
      { type: 'CN', value: 'a,b' }, { type: '2.5.4.5', value: '1' }, { type: 'O', value: 'été' },
    ])
    expect(parseSubject('CN=#0c0161')).toEqual([{ type: 'CN', value: '#0c0161', hex: true }])
  })
})

describe('duplicateCertificate', () => {
  const { initialData, notes } = duplicateCertificate(CERT)

  it('reads the subject from the subject string, first value of a repeated type', () => {
    expect(initialData).toMatchObject({
      cn: 'web.example.test', organization: 'Example, Inc.', organizational_unit: 'Ops', country: 'FR',
      state: 'Ile-de-France', locality: 'Paris', email: 'ops@example.test',
    })
    expect(notes).toContainEqual({ key: 'certificates.duplicate.notes.subjectRepeated', params: { type: 'OU' } })
  })

  it('keeps the SAN types the form carries and lists the others', () => {
    expect(initialData.sans).toEqual([
      { type: 'dns', value: 'web.example.test' }, { type: 'ip', value: '192.0.2.10' }, { type: 'upn', value: 'svc@example.test' },
    ])
    expect(notes).toContainEqual({ key: 'certificates.duplicate.notes.sanType', params: { type: 'DirName', value: 'CN=x' } })
  })

  it('asks the same key type, never the key, and the original duration', () => {
    expect(initialData).toMatchObject({ key_type: 'ecdsa', key_size: '384', validity_days: 90 })
    expect(initialData.duplicate.key).toBe('EC-P384')
    expect(JSON.stringify(initialData)).not.toMatch(/AA:BB|ocsp\.example|crl\.example|serial/)
  })

  it('duplicates a certificate of an hour as an hour, in seconds, and seeds a template of an hour (#477)', () => {
    const short = { ...CERT, valid_from: '2026-12-06T11:45:00Z', valid_to: '2026-12-06T13:00:00Z' }
    const dup = duplicateCertificate(short).initialData
    expect(dup.validity_seconds).toBe(3600)
    expect(dup).not.toHaveProperty('validity_days')
    expect(templateSeedFromCertificate(short).seed).toMatchObject({ validity_seconds: 3600 })
  })

  it('duplicates a certificate of 30 hours for 30 hours, not one day (#477)', () => {
    const odd = { ...CERT, valid_from: '2026-12-06T11:45:00Z', valid_to: '2026-12-07T18:00:00Z' }
    const dup = duplicateCertificate(odd).initialData
    expect(dup.validity_seconds).toBe(30 * 3600)
    expect(dup).not.toHaveProperty('validity_days')
    expect(templateSeedFromCertificate(odd).seed).toMatchObject({ validity_seconds: 30 * 3600 })
  })

  it('takes the key usage, and the type its EKUs cover with the rest as extras', () => {
    expect(initialData.key_usage).toEqual(['digitalSignature', 'keyAgreement'])
    // The stored type while its EKUs are all there, else the widest that fits
    expect(initialData.cert_type).toBe('server')
    expect(initialData.extra_ekus).toEqual(['1.3.6.1.5.5.7.3.2', '1.3.6.1.5.5.7.3.8'])
    const other = duplicateCertificate({ ...CERT, cert_type: 'email_cert' }).initialData
    expect(other.cert_type).toBe('combined')
    expect(other.extra_ekus).toEqual(['1.3.6.1.5.5.7.3.8'])
  })

  it('carries OCSP must-staple and the accepted extensions only, and lists the others', () => {
    expect(initialData.ocsp_must_staple).toBe(true)
    expect(initialData.customExt).toEqual([{ oid: '1.3.6.1.4.1.32473.1', critical: true, value: '0500' }])
    const ext = notes.find((n) => n.key.endsWith('.extensions'))
    expect(ext.params.list.split(', ')).toEqual(['msApplicationPolicies', 'futureUcm', 'certificatePolicies'])
    expect(ext.params.list).not.toMatch(/ntdsCaSecurityExt|TLSFeature/)
  })

  it('hands the CA and the template to the form by reference', () => {
    expect(initialData.duplicate).toMatchObject({ ca_ref: 'ab12cd34', template_id: 7, ca_name: 'Services CA' })
  })

  it('drops anyExtendedKeyUsage and the CA bits, says a hybrid half and a protocol certificate', () => {
    const odd = duplicateCertificate({
      ...CERT, source: 'acme', hybrid_role: 'classical', key_type: 'Ed25519', key_algorithm: 'Ed25519', subject: 'O=Only',
      valid_from: '2010-01-01T00:00:00Z', valid_to: '2030-01-01T00:00:00Z',
      extensions: { key_usage: { usages: ['digitalSignature', 'keyCertSign'] },
        extended_key_usage: { usages: [{ name: 'anyExtendedKeyUsage', oid: '2.5.29.37.0' }] } },
    })
    // Twenty years are kept: no ceiling of ten years (#497)
    expect(keys(odd.notes)).toEqual(expect.arrayContaining(['noCommonName', 'key', 'caKeyUsage', 'anyEku', 'hybrid', 'protocol']))
    expect(keys(odd.notes)).not.toContain('validity')
    expect(odd.initialData).toMatchObject({ key_usage: ['digitalSignature'], cert_type: 'custom', extra_ekus: [], validity_days: 7305 })
    expect(odd.initialData).not.toHaveProperty('key_type')
  })

  it('names the enrollment protocol by its label, and only for a protocol source', () => {
    const protocolOf = (source) => duplicateCertificate({ ...CERT, source }).notes.find((n) => n.key.endsWith('.protocol'))
    expect(protocolOf('acme')).toEqual({ key: 'certificates.duplicate.notes.protocol', labels: { source: 'certificates.sourceAcme' } })
    expect(protocolOf('scep').labels.source).toBe('certificates.sourceScep')
    expect(protocolOf('est').labels.source).toBe('certificates.sourceEst')
    expect(protocolOf('msca').labels.source).toBe('certificates.sourceMsca')
    expect(protocolOf('wstep').labels.source).toBe('certificates.sourceWstep')
    for (const source of ['manual', 'import', 'imported', 'upload', 'approval', 'acme_client', 'web', 'csr', 'mtls', undefined]) {
      expect(protocolOf(source)).toBeUndefined()
    }
  })

  it('reads contentCommitment as nonRepudiation', () => {
    const { initialData: d } = duplicateCertificate({ ...CERT, extensions: { key_usage: { usages: ['nonRepudiation'] } } })
    expect(d.key_usage).toEqual(['nonRepudiation'])
  })
})

describe('resolving the CA and the template once the lists are loaded', () => {
  const dup = duplicateCertificate(CERT).initialData.duplicate

  it('keeps the CA when the operator may issue from it, else none with a note', () => {
    expect(resolveDuplicateCa(dup, [{ id: 3, refid: 'ab12cd34' }])).toEqual({ caId: '3' })
    expect(resolveDuplicateCa(dup, [{ id: 4, refid: 'other' }])).toEqual({
      caId: '', note: { key: 'certificates.duplicate.notes.ca', params: { name: 'Services CA' } } })
  })

  it('keeps an active template only', () => {
    expect(resolveDuplicateTemplate(dup, [{ id: 7, is_active: true }]).template).toEqual({ id: 7, is_active: true })
    expect(resolveDuplicateTemplate(dup, [{ id: 7, is_active: false }]).note.key).toBe('certificates.duplicate.notes.template')
    expect(resolveDuplicateTemplate(dup, []).note.key).toBe('certificates.duplicate.notes.template')
    expect(resolveDuplicateTemplate({ template_id: null }, [])).toEqual({ template: null })
  })
})

describe('isCaCertificate', () => {
  it('reads BasicConstraints cA', () => {
    expect(isCaCertificate(CERT)).toBe(false)
    expect(isCaCertificate({ extensions: { basic_constraints: { ca: true } } })).toBe(true)
    expect(isCaCertificate({})).toBe(false)
  })
})

describe('templateSeedFromCertificate', () => {
  const qcCert = {
    ...CERT,
    extensions: { ...CERT.extensions, qc_statements: { compliance: true, type: 'web', other: ['1.2.3.4'], critical: false } },
  }
  const { seed, notes, sanTypes } = templateSeedFromCertificate(qcCert, { takenNames: ['web.example.test template'] })

  it('names it after the CN, unique among the templates', () => {
    expect(seed.name).toBe('web.example.test template (2)')
    expect(uniqueTemplateName('A', ['a', 'A (2)'])).toBe('A (3)')
    const named = templateSeedFromCertificate(qcCert, { nameFor: (cn) => `Modèle ${cn}`, takenNames: ['Modèle web.example.test'] })
    expect(named.seed.name).toBe('Modèle web.example.test (2)')
    expect(seed).not.toHaveProperty('id')
  })

  it('without a CN, names it after the first DNS SAN, else the given fallback', () => {
    const noCn = { ...qcCert, cn: undefined, common_name: undefined, subject: 'O=Example' }
    expect(templateSeedFromCertificate(noCn).seed.name).toBe('web.example.test template')
    const noSan = { ...noCn, extensions: { ...noCn.extensions, subject_alt_names: { entries: [{ type: 'IP', value: '192.0.2.10' }] } } }
    expect(templateSeedFromCertificate(noSan, { fallbackCn: 'Certificat' }).seed.name).toBe('Certificat template')
  })

  it('keeps O, OU, C, ST and L in the subject, never CN nor email', () => {
    expect(seed.dn_template).toEqual({ O: 'Example, Inc.', OU: 'Ops', C: 'FR', ST: 'Ile-de-France', L: 'Paris' })
  })

  it('carries usages, validity, a valid type, a known key type, unqualified policies and decoded QC', () => {
    expect(seed).toMatchObject({ template_type: 'custom', key_type: 'EC-P384', validity_days: 90, enforce_san_types: true })
    expect(seed.extensions_template).toEqual({
      key_usage: ['digitalSignature', 'keyAgreement'], extended_key_usage: ['serverAuth', 'clientAuth', 'timeStamping'],
      san_types: ['dns', 'ip', 'upn'], qc_statements: { compliance: true, type: 'web' }, certificate_policies: ['0.4.0.194112.1.4'],
    })
    expect(sanTypes).toEqual(['dns', 'ip', 'upn'])
    expect(seed.custom_extensions).toEqual([{ oid: '1.3.6.1.4.1.32473.1', critical: true, value: '0500' }])
    expect(keys(notes)).toEqual(expect.arrayContaining(['qualifiedPolicies', 'qcOther', 'extensions']))
  })

  it('keeps a reserved CA/B Forum OID first, qualified or not, out of the qualified note (#477)', () => {
    const OV = '2.23.140.1.2.2'
    const ov = { ...CERT, extensions: { ...CERT.extensions, certificate_policies: { policies: [
      { oid: OV, qualifiers: [{ type: 'CPS', value: 'http://cps' }] },
      { oid: '0.4.0.194112.1.4' },
    ] } } }
    const { seed: s, notes: n } = templateSeedFromCertificate(ov)
    expect(s.extensions_template.certificate_policies).toEqual([OV, '0.4.0.194112.1.4'])
    expect(keys(n)).not.toContain('qualifiedPolicies')
  })

  it('leaves anyPolicy out beside a reserved OID, with a note (#477)', () => {
    const DV = '2.23.140.1.2.1', ANY = '2.5.29.32.0'
    const policies = [{ oid: ANY }, { oid: DV, qualifiers: [{ type: 'CPS', value: 'http://cps' }] }, { oid: '1.2.3.4' }]
    const dv = { ...CERT, extensions: { ...CERT.extensions, certificate_policies: { policies } } }
    const { seed: s, notes: n } = templateSeedFromCertificate(dv)
    expect(s.extensions_template.certificate_policies).toEqual([DV, '1.2.3.4'])
    expect(keys(n)).toContain('anyPolicy')
    const plain = { ...CERT, extensions: { ...CERT.extensions, certificate_policies: { policies: [{ oid: ANY }] } } }
    const { seed: p, notes: pn } = templateSeedFromCertificate(plain)
    expect(p.extensions_template.certificate_policies).toEqual([ANY])
    expect(keys(pn)).not.toContain('anyPolicy')
  })

  it('leaves a qualified anyPolicy out beside a reserved OID under the anyPolicy note (#477)', () => {
    const DV = '2.23.140.1.2.1', ANY = '2.5.29.32.0'
    const policies = [{ oid: ANY, qualifiers: [{ type: 'CPS', value: 'http://cps' }] }, { oid: DV }]
    const { seed: s, notes: n } = templateSeedFromCertificate({ ...CERT, extensions: { ...CERT.extensions, certificate_policies: { policies } } })
    expect(s.extensions_template.certificate_policies).toEqual([DV])
    expect(keys(n)).toContain('anyPolicy')
    expect(keys(n)).not.toContain('qualifiedPolicies')
  })

  it('keeps each reserved OID once, two distinct ones with the conflict note (#477)', () => {
    const DV = '2.23.140.1.2.1', OV = '2.23.140.1.2.2'
    const seedOf = (policies) => templateSeedFromCertificate({ ...CERT, extensions: { ...CERT.extensions, certificate_policies: { policies } } })
    const twice = seedOf([{ oid: DV }, { oid: DV, qualifiers: [{ type: 'CPS', value: 'http://cps' }] }])
    expect(twice.seed.extensions_template.certificate_policies).toEqual([DV])
    expect(keys(twice.notes)).not.toContain('validationTypes')
    const both = seedOf([{ oid: DV }, { oid: OV }])
    expect(both.seed.extensions_template.certificate_policies).toEqual([DV, OV])
    expect(both.notes.find((x) => x.key.endsWith('validationTypes'))?.params).toEqual({ list: `${DV}, ${OV}` })
  })

  it('leaves an unknown key type to the server default and maps template types', () => {
    const { seed: ed, notes: n } = templateSeedFromCertificate({ ...CERT, key_type: 'Ed25519', key_algorithm: 'Ed25519' })
    expect(ed.key_type).toBe('')
    expect(keys(n)).toContain('keyType')
    expect(templateTypeFor(['1.3.6.1.5.5.7.3.1'])).toBe('web_server')
    expect(templateTypeFor(['1.3.6.1.5.5.7.3.4'])).toBe('email')
    expect(templateTypeFor(['1.3.6.1.5.5.7.3.2', '1.3.6.1.4.1.311.20.2.2'])).toBe('smartcard_logon')
  })
})

// #474: a file read by POST /certificates/prefill has the detail's shape; what only a stored row has is empty
const asFile = (stored, issuer = stored.caref) => ({
  ...stored, id: null, refid: null, caref: issuer, template_id: null, source: 'import', created_at: null,
  chain_status: null, revocation_published: null, ocsp_answers_revocation: null, local_revocation_lift: null,
  related_on_hold_id: null, ct_scts: null,
})

describe('duplicateCertificate from a file', () => {
  const IMPORTED = { ...CERT, template_id: null, source: 'import' }

  it('gives the prefill of the stored certificate it was read from', () => {
    const stored = duplicateCertificate(IMPORTED)
    const read = duplicateCertificate(asFile(IMPORTED), { file: { name: 'web.pem', count: 1 } })
    const { duplicate: storedMeta, ...storedForm } = stored.initialData
    const { duplicate: fileMeta, ...fileForm } = read.initialData
    expect(fileForm).toEqual(storedForm)
    expect(read.notes).toEqual(stored.notes)
    expect(fileMeta).toEqual({ ...storedMeta, id: null, file: 'web.pem' })
    expect(JSON.stringify(read.initialData)).not.toMatch(/AA:BB|serial/)
  })

  it('says that only the first of several certificates is read', () => {
    const { notes } = duplicateCertificate(asFile(IMPORTED), { file: { name: 'chain.pem', count: 3 } })
    expect(notes[0]).toEqual({ key: 'certificates.duplicate.notes.firstOfMany', params: { count: 2 } })
  })

  it('leaves the CA empty, said as a file\'s, when the server named none the operator may use', () => {
    const { initialData } = duplicateCertificate(asFile(IMPORTED, null), { file: { name: 'web.pem', count: 1 } })
    expect(resolveDuplicateCa(initialData.duplicate, [{ id: 3, refid: 'ab12cd34' }])).toEqual({
      caId: '', note: { key: 'certificates.duplicate.notes.caFromFile', params: { name: 'Services CA' } },
    })
    const named = duplicateCertificate(asFile(IMPORTED), { file: { name: 'web.pem', count: 1 } }).initialData
    expect(resolveDuplicateCa(named.duplicate, [{ id: 3, refid: 'ab12cd34' }])).toEqual({ caId: '3' })
  })
})
