/** The forest wizard's pure rules: the service host, the account name, the Kerberos policy URL, readiness, names. */
import { describe, it, expect } from 'vitest'
import {
  accountNameProblem, defaultServiceHost, forestReadiness, kerberosPolicyUrl, normalizeServiceHost,
  sameSpn, serviceHostProblem, spnOf, uniqueProfileName,
} from '../windowsForest'

describe('the service host', () => {
  it('service host normalised and refused when it carries a scheme, a port, a path or no dot', () => {
    expect(normalizeServiceHost('  UCM.Example.COM ')).toBe('ucm.example.com')
    expect(serviceHostProblem(' UCM.Example.com ')).toBeNull()
    expect(serviceHostProblem('https://ucm.example.com')).toBe('scheme')
    expect(serviceHostProblem('ucm.example.com:8443')).toBe('port')
    expect(serviceHostProblem('ucm.example.com/xcep')).toBe('path')
    expect(serviceHostProblem('ucm')).toBe('noDot')
    expect(serviceHostProblem('ucm example.com')).toBe('spaces')
    expect(serviceHostProblem('')).toBe('required')
    expect(serviceHostProblem('192.168.1.10')).toBe('ip')
    expect(serviceHostProblem('-ucm.example.com')).toBe('label')
    expect(serviceHostProblem('ucm..example.com')).toBe('label')
    expect(serviceHostProblem('ucm_x.example.com')).toBe('label')
    expect(serviceHostProblem(`${'a'.repeat(64)}.example.com`)).toBe('label')
    expect(spnOf(' UCM.Example.com ')).toBe('HTTP/ucm.example.com')
  })

  it('is pre-filled by the SPN host, else by a page host with a dot that is no address', () => {
    expect(defaultServiceHost('HTTP/UCM.example.com@CORP.EXAMPLE', 'page.example.com')).toBe('ucm.example.com')
    expect(defaultServiceHost('', 'page.example.com')).toBe('page.example.com')
    expect(defaultServiceHost('', 'localhost')).toBe('')
    expect(defaultServiceHost('', '10.0.0.4')).toBe('')
    expect(defaultServiceHost('', 'netbox')).toBe('')
  })

  it('a saved SPN of the same service and host, its case or realm aside, is the same', () => {
    expect(sameSpn('HTTP/UCM.example.com@CORP.EXAMPLE', 'ucm.example.com')).toBe(true)
    expect(sameSpn('host/ucm.example.com', 'ucm.example.com')).toBe(false)
    expect(sameSpn('HTTP/other.example.com', 'ucm.example.com')).toBe(false)
    expect(sameSpn('', 'ucm.example.com')).toBe(false)
  })
})

describe('the account name', () => {
  it('account name problems', () => {
    expect(accountNameProblem('svc-ucm')).toBeNull()
    expect(accountNameProblem('svc_ucm.2')).toBeNull()
    expect(accountNameProblem('')).toBe('required')
    expect(accountNameProblem('a'.repeat(21))).toBe('length')
    expect(accountNameProblem('a'.repeat(20))).toBeNull()
    expect(accountNameProblem('svc ucm')).toBe('chars')
    expect(accountNameProblem('svc$ucm')).toBe('chars')
    expect(accountNameProblem('CORP\\svc')).toBe('chars')
    expect(accountNameProblem('svc-ucm.')).toBe('dot')
    // PowerShell reads a leading hyphen as a parameter name
    expect(accountNameProblem('-x')).toBe('dash')
    expect(accountNameProblem('-Enabled')).toBe('dash')
    expect(accountNameProblem('x-')).toBeNull()
  })
})

describe('the Kerberos policy URL', () => {
  it('kerberos policy url keeps a non default port and drops 443', () => {
    const path = '/ADPolicyProvider_CEP_Kerberos/service.svc'
    expect(kerberosPolicyUrl('ucm.example.com', '8443')).toBe(`https://ucm.example.com:8443${path}`)
    expect(kerberosPolicyUrl('ucm.example.com', '443')).toBe(`https://ucm.example.com${path}`)
    expect(kerberosPolicyUrl('ucm.example.com', '')).toBe(`https://ucm.example.com${path}`)
  })
})

describe('forest readiness', () => {
  const settings = {
    xcep_enabled: true, wstep_enabled: true, kerberos_enabled: true, library_available: true,
    kerberos_spn: 'HTTP/ucm.example.com', keytab_entries: [{ realm: 'CORP.EXAMPLE' }],
  }
  const profile = { realm: 'CORP.EXAMPLE', enabled: true, kerberos_refusal: null, template_ids: [] }
  const connector = { enabled: true, health_fresh: true, health: { state: 'up' } }
  const templates = [{ id: 1, autoenroll_enabled: true, is_active: true }]
  const missing = (...args) => forestReadiness(...args).filter((i) => !i.ok).map((i) => i.key)

  it('forestReadiness lists each missing item', () => {
    expect(forestReadiness(settings, profile, connector, templates).map((i) => i.key)).toEqual(
      ['xcep', 'wstep', 'kerberos', 'library', 'spn', 'realmKey', 'connector', 'templates', 'enabled', 'served'])
    expect(missing(settings, profile, connector, templates)).toEqual([])
    expect(missing({ ...settings, xcep_enabled: false }, profile, connector, templates)).toEqual(['xcep'])
    expect(missing({ ...settings, wstep_enabled: false }, profile, connector, templates)).toEqual(['wstep'])
    expect(missing({ ...settings, kerberos_enabled: false }, profile, connector, templates)).toEqual(['kerberos'])
    expect(missing({ ...settings, library_available: false }, profile, connector, templates)).toEqual(['library'])
    expect(missing({ ...settings, kerberos_spn: '' }, profile, connector, templates)).toEqual(['spn'])
    expect(missing({ ...settings, keytab_entries: [{ realm: 'OTHER' }] }, profile, connector, templates)).toEqual(['realmKey'])
    expect(missing(settings, profile, { ...connector, enabled: false }, templates)).toEqual(['connector'])
    expect(missing(settings, profile, { ...connector, health_fresh: false }, templates)).toEqual(['connector'])
    expect(missing(settings, profile, { ...connector, health: { state: 'down' } }, templates)).toEqual(['connector'])
    expect(missing(settings, profile, null, templates)).toEqual(['connector'])
    expect(missing(settings, profile, connector, [{ id: 1, autoenroll_enabled: false }])).toEqual(['templates'])
    expect(missing(settings, profile, connector, [{ id: 1, autoenroll_enabled: true, is_active: false }])).toEqual(['templates'])
    // A profile offering templates counts only those it offers
    expect(missing(settings, { ...profile, template_ids: [2] }, connector, templates)).toEqual(['templates'])
    expect(missing(settings, { ...profile, enabled: false }, connector, templates)).toEqual(['enabled'])
    expect(missing(settings, { ...profile, kerberos_refusal: 'no key' }, connector, templates)).toEqual(['served'])
  })
})

describe('the profile name', () => {
  it('unique profile name', () => {
    expect(uniqueProfileName('CORP.EXAMPLE', [])).toBe('CORP.EXAMPLE')
    expect(uniqueProfileName('CORP.EXAMPLE', ['corp.example'])).toBe('CORP.EXAMPLE (2)')
    expect(uniqueProfileName('CORP.EXAMPLE', ['CORP.EXAMPLE', 'CORP.EXAMPLE (2)'])).toBe('CORP.EXAMPLE (3)')
  })
})
