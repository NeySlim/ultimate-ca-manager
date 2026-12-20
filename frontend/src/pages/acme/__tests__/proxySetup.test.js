/**
 * The rules of the proxy setup that the server applies too: the presets' Let's Encrypt URLs are the
 * model's, the single-TXT providers are the ones the server marks, zones, labels, slugs and e-mail.
 */
import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { ACME_CA_PRESETS, DEFAULT_CA_PRESET, LE_PRODUCTION_URL, LE_STAGING_URL, caPreset, haricaDirectoryUrl, presetDirectoryUrl } from '../caPresets'
import { SINGLE_TXT_VALUE_TYPES, normalizeZones, slugifyLabel, uniqueLabel, contactEmailProblem, proxyActivation, proxyDirectoryUrl } from '../proxySetup'

const BACKEND = join(__dirname, '..', '..', '..', '..', '..', 'backend')

describe('the CA presets', () => {
  it('uses the Let\'s Encrypt URLs of the model', () => {
    const model = readFileSync(join(BACKEND, 'models', 'acme_client_account.py'), 'utf8')
    const constant = (name) => model.match(new RegExp(`${name}\\s*=\\s*"([^"]+)"`))[1]
    expect(LE_PRODUCTION_URL).toBe(constant('LE_PRODUCTION_URL'))
    expect(LE_STAGING_URL).toBe(constant('LE_STAGING_URL'))
    expect(caPreset('letsencrypt').directoryUrl).toBe(constant('LE_PRODUCTION_URL'))
    expect(caPreset('letsencrypt-staging').directoryUrl).toBe(constant('LE_STAGING_URL'))
  })

  it('offers Let\'s Encrypt production by default, then staging, ZeroSSL, GTS, HARICA and another CA', () => {
    expect(DEFAULT_CA_PRESET).toBe('letsencrypt')
    expect(ACME_CA_PRESETS.map((p) => p.id)).toEqual(['letsencrypt', 'letsencrypt-staging', 'zerossl', 'gts', 'harica', 'other'])
    expect(ACME_CA_PRESETS.filter((p) => p.eab).map((p) => p.id)).toEqual(['zerossl', 'gts', 'harica'])
    expect(caPreset('zerossl').directoryUrl).toBe('https://acme.zerossl.com/v2/DV90')
    expect(caPreset('gts').directoryUrl).toBe('https://dv.acme-v02.api.pki.goog/directory')
  })

  it('builds HARICA\'s URL from the token or from the whole URL pasted, and nothing without either', () => {
    expect(haricaDirectoryUrl('abc-123')).toBe('https://acme-v02.harica.gr/acme/abc-123/directory')
    expect(haricaDirectoryUrl(' https://acme-v02.harica.gr/acme/abc-123/directory ')).toBe('https://acme-v02.harica.gr/acme/abc-123/directory')
    expect(haricaDirectoryUrl('')).toBeNull()
    expect(haricaDirectoryUrl('https://evil.example/acme/x/directory')).toBeNull()
    expect(presetDirectoryUrl(caPreset('harica'), { token: '' })).toBeNull()
    expect(presetDirectoryUrl(caPreset('other'), { url: 'https://acme.example.net/directory' })).toBe('https://acme.example.net/directory')
    expect(presetDirectoryUrl(caPreset('other'), { url: 'http://acme.example.net/directory' })).toBeNull()
  })
})

describe('the providers holding one TXT value', () => {
  it('are the ones the server marks SINGLE_TXT_VALUE = True', () => {
    const dir = join(BACKEND, 'services', 'acme', 'dns_providers')
    const marked = readdirSync(dir).filter((f) => f.endsWith('.py'))
      .map((f) => readFileSync(join(dir, f), 'utf8'))
      .filter((src) => /^\s+SINGLE_TXT_VALUE\s*=\s*True\b/m.test(src))
      .map((src) => src.match(/PROVIDER_TYPE\s*=\s*["']([^"']+)["']/)[1])
      .sort()
    expect(marked).toEqual(SINGLE_TXT_VALUE_TYPES)
  })
})

describe('the zones typed', () => {
  it('are lower case, without the wildcard nor the final dot, each once', () => {
    expect(normalizeZones('Example.COM\n*.example.com, foo.org.\n\nbar.net , foo.org')).toEqual(['example.com', 'foo.org', 'bar.net'])
    expect(normalizeZones('  ')).toEqual([])
  })
})

describe('labels and slugs', () => {
  it('makes a label unique with (2), (3)…', () => {
    expect(uniqueLabel('ZeroSSL', ['Other'])).toBe('ZeroSSL')
    expect(uniqueLabel('ZeroSSL', ['ZeroSSL'])).toBe('ZeroSSL (2)')
    expect(uniqueLabel('ZeroSSL', ['zerossl', 'ZeroSSL (2)'])).toBe('ZeroSSL (3)')
  })

  it('derives the slug as the server does', () => {
    expect(slugifyLabel("Let's Encrypt (production)")).toBe('let-s-encrypt-production')
    expect(slugifyLabel('Directory')).toBe('directory-ca')
    expect(slugifyLabel('---')).toBe('ca')
  })
})

describe('the contact e-mail', () => {
  it('needs a public domain', () => {
    expect(contactEmailProblem('ops@example.com')).toBeNull()
    expect(contactEmailProblem('ops@corp.lan')).toBe('private')
    expect(contactEmailProblem('ops@pki.internal')).toBe('private')
    expect(contactEmailProblem('ops')).toBe('format')
    expect(contactEmailProblem('')).toBe('format')
  })
})

describe('the proxy path of an account', () => {
  it('tells the four cases apart', () => {
    expect(proxyActivation({ id: 3, proxy_enabled: true, proxy_slug: 'zerossl' }, { proxy_acme_account_id: 3 })).toBe('slug')
    expect(proxyActivation({ id: 3 }, { proxy_acme_account_id: null })).toBe('free')
    expect(proxyActivation({ id: 3 }, { proxy_acme_account_id: 3 })).toBe('self')
    expect(proxyActivation({ id: 3 }, { proxy_acme_account_id: 1 })).toBe('other')
  })

  it('gives the default directory or the account\'s own', () => {
    expect(proxyDirectoryUrl('https://u/acme/proxy', { id: 3 })).toBe('https://u/acme/proxy/directory')
    expect(proxyDirectoryUrl('https://u/acme/proxy', { id: 3, proxy_enabled: true, proxy_slug: 'zerossl' })).toBe('https://u/acme/proxy/zerossl/directory')
  })
})
