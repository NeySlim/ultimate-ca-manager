/**
 * The values a SCEP profile is declared with on the other side (Intune, an MDM, a device), as the
 * Intune guide gives them: the URL per platform, the Root Certificate, the template's usages and
 * validity under Intune's names, the trusted certificates to deploy, the Cisco IOS snippet.
 */
import { describe, it, expect } from 'vitest'
import {
  scepUrl, httpScepUrl, rootCertificate, templateValues, trustedCertificates, ciscoSnippet, isLocalAddress, INTUNE_VALUES,
} from '../scepValues'

const ROOT = { id: 1, name: 'Root CA', is_root: true }
const ISSUING = { id: 3, name: 'Issuing CA', is_root: false, parent_id: 1 }
const DETAILS = {
  1: { thumbprint_sha1: 'AA:BB:01', thumbprint_sha256: 'AA:BB:256' },
  3: { thumbprint_sha1: 'CC:DD:03', thumbprint_sha256: 'CC:DD:256' },
}

describe('Windows URL has no /pkiclient.exe, iOS and devices keep it', () => {
  it('to the byte', () => {
    expect(scepUrl('https://ucm.example.com:8443', 'intune-windows', 'windows')).toBe('https://ucm.example.com:8443/scep/intune-windows')
    expect(scepUrl('https://ucm.example.com:8443', 'intune-windows', 'ios')).toBe('https://ucm.example.com:8443/scep/intune-windows/pkiclient.exe')
    expect(scepUrl('https://ucm.example.com:8443', 'devices', 'device')).toBe('https://ucm.example.com:8443/scep/devices/pkiclient.exe')
  })

  it('follows the public address typed, its trailing slashes and spaces dropped', () => {
    expect(scepUrl(' https://scep.example.net/ ', 'mdm', 'windows')).toBe('https://scep.example.net/scep/mdm')
    expect(scepUrl('https://UCMProxy-contoso.msappproxy.net//', 'mdm', 'ios')).toBe('https://UCMProxy-contoso.msappproxy.net/scep/mdm/pkiclient.exe')
  })

  it('gives the HTTP address from the protocol base URL, none without one', () => {
    expect(httpScepUrl('http://pki.example.com:8080', 'devices')).toBe('http://pki.example.com:8080/scep/devices/pkiclient.exe')
    expect(httpScepUrl('', 'devices')).toBeNull()
  })
})

describe('Root Certificate: issuing CA without RA, root with RA, SHA-1 thumbprint', () => {
  it('names the issuing CA on Windows without RA and on iOS', () => {
    expect(rootCertificate({ platform: 'windows', raEnabled: false, issuing: ISSUING, root: ROOT, details: DETAILS }))
      .toEqual({ ca: ISSUING, role: 'issuing', sha1: 'CC:DD:03' })
    expect(rootCertificate({ platform: 'ios', raEnabled: true, issuing: ISSUING, root: ROOT, details: DETAILS }))
      .toEqual({ ca: ISSUING, role: 'issuing', sha1: 'CC:DD:03' })
  })

  it('names the root on Windows with RA, its thumbprint unknown when its detail was refused', () => {
    expect(rootCertificate({ platform: 'windows', raEnabled: true, issuing: ISSUING, root: ROOT, details: DETAILS }))
      .toEqual({ ca: ROOT, role: 'root', sha1: 'AA:BB:01' })
    expect(rootCertificate({ platform: 'windows', raEnabled: true, issuing: ISSUING, root: ROOT, details: { 3: DETAILS[3] } }))
      .toEqual({ ca: ROOT, role: 'root', sha1: null })
    expect(rootCertificate({ platform: 'windows', raEnabled: true, issuing: ISSUING, root: null, details: DETAILS }))
      .toEqual({ ca: null, role: 'root', sha1: null })
  })
})

describe('key usage, EKU and validity from the template', () => {
  it('in Intune\'s names, an unknown name or OID as it came', () => {
    const tpl = { validity_days: 397, extensions_template: { key_usage: ['digitalSignature', 'keyEncipherment', 'keyAgreement'],
      extended_key_usage: ['clientAuth', '1.3.6.1.5.5.7.3.1', 'msSmartcardLogin', '1.2.3.4.5'] } }
    expect(templateValues(tpl)).toEqual({
      keyUsage: ['Digital signature', 'Key encipherment', 'keyAgreement'],
      eku: ['Client Authentication (1.3.6.1.5.5.7.3.2)', 'Server Authentication (1.3.6.1.5.5.7.3.1)',
        'Smart Card Logon (1.3.6.1.4.1.311.20.2.2)', '1.2.3.4.5'],
      validityDays: 397,
    })
  })

  it('reads extensions kept as JSON text, and leaves out what the template does not say', () => {
    expect(templateValues({ extensions_template: '{"key_usage":["digitalSignature"]}' }))
      .toEqual({ keyUsage: ['Digital signature'], eku: [], validityDays: null })
  })

  it('without a template: no lines', () => {
    expect(templateValues(null)).toBeNull()
  })

  it('keeps the fixed Intune values of the guide', () => {
    expect(INTUNE_VALUES).toEqual({
      certificateType: 'Device', subjectName: 'CN={{DeviceId}}', sanType: 'URI', sanValue: 'IntuneDeviceId://{{DeviceId}}',
      hash: 'SHA-2', renewal: '20', keySize: '2048',
    })
  })
})

describe('trusted certificates per platform', () => {
  it('Windows: the root in Root, the issuing CA in Intermediate', () => {
    expect(trustedCertificates({ platform: 'windows', chain: [ROOT, ISSUING], complete: true })).toEqual([
      { ca: ROOT, role: 'root', store: 'Root' }, { ca: ISSUING, role: 'issuing', store: 'Intermediate' },
    ])
  })

  it('iOS: the root and the issuing CA, no store', () => {
    expect(trustedCertificates({ platform: 'ios', chain: [ROOT, ISSUING], complete: true })).toEqual([
      { ca: ROOT, role: 'root', store: null }, { ca: ISSUING, role: 'issuing', store: null },
    ])
  })

  it('a root chosen directly: one certificate', () => {
    expect(trustedCertificates({ platform: 'windows', chain: [ROOT], complete: true })).toEqual([{ ca: ROOT, role: 'root', store: 'Root' }])
    expect(trustedCertificates({ platform: 'ios', chain: [ROOT], complete: true })).toEqual([{ ca: ROOT, role: 'root', store: null }])
  })

  it('a deeper chain puts every CA under the root in Intermediate; a root outside UCM stays named, unknown', () => {
    const policy = { id: 2, name: 'Policy', is_root: false, parent_id: 1 }
    expect(trustedCertificates({ platform: 'windows', chain: [ROOT, policy, ISSUING], complete: true }).map((e) => [e.ca.id, e.role, e.store]))
      .toEqual([[1, 'root', 'Root'], [2, 'intermediate', 'Intermediate'], [3, 'issuing', 'Intermediate']])
    expect(trustedCertificates({ platform: 'windows', chain: [ISSUING], complete: false })).toEqual([
      { ca: null, role: 'root', store: 'Root' }, { ca: ISSUING, role: 'issuing', store: 'Intermediate' },
    ])
  })
})

describe('Cisco snippet carries the profile URL', () => {
  it('in its enrollment url line', () => {
    const text = ciscoSnippet('http://pki.example.com:8080/scep/routers/pkiclient.exe')
    expect(text.split('\n')).toContain(' enrollment url http://pki.example.com:8080/scep/routers/pkiclient.exe')
    expect(text.startsWith('crypto ca trustpoint UCM-CA\n')).toBe(true)
    expect(text.endsWith('crypto ca enroll UCM-CA')).toBe(true)
  })
})

describe('an address the devices cannot reach', () => {
  it.each(['https://localhost:8443', 'https://ucm.localhost', 'https://127.0.0.1:8443', 'http://127.1.2.3', 'https://[::1]:8443', 'https://0.0.0.0', 'https://ucm', ' https://pki:8443/ '])(
    '%s is local', (base) => expect(isLocalAddress(base)).toBe(true))
  it.each(['https://ucm.example.com', 'https://10.0.0.5:8443', 'https://192.168.1.10', 'https://[2001:db8::1]', 'https://127.example.com', '', 'ucm'])(
    '%s is not', (base) => expect(isLocalAddress(base)).toBe(false))
})
