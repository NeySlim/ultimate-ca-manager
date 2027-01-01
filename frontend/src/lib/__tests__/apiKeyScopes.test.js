import { describe, expect, it } from 'vitest'
import { API_KEY_SCOPES, apiKeyScopePermissions, apiKeyScopeLabel } from '../apiKeyScopes'

describe('API key scope presets', () => {
  it('Certificates Only issues X.509 and SSH certificates, and manages no CA', () => {
    expect([...API_KEY_SCOPES.certificates].sort()).toEqual([
      'read:certificates', 'write:certificates', 'read:cas', 'read:crl',
      'read:ssh', 'write:ssh', 'read:ssh_cas',
    ].sort())
  })

  it('an unknown scope falls back to full access, as before', () => {
    expect(apiKeyScopePermissions('certificates')).toEqual(API_KEY_SCOPES.certificates)
    expect(apiKeyScopePermissions('nope')).toEqual(['*'])
  })

  it('Certificates Only keeps to what the account holds', () => {
    const held = ['read:certificates', 'write:certificates', 'read:cas', 'read:crl']
    expect(apiKeyScopePermissions('certificates', (p) => held.includes(p))).toEqual(held)
  })

  it('Instance management holds what a fleet console needs, and no admin:system', () => {
    expect([...API_KEY_SCOPES.instance].sort()).toEqual(
      ['read:instance', 'read:settings', 'write:backups', 'write:updates'])
  })

  it('keeps the wildcard presets of an administrator', () => {
    expect(apiKeyScopePermissions('read', () => true, ['*'])).toEqual(['read:*'])
    expect(apiKeyScopePermissions('readwrite', () => true, ['*'])).toEqual(['read:*', 'write:*'])
    expect(apiKeyScopePermissions('full', () => true, ['*'])).toEqual(['*'])
  })

  it('names what any other account holds: the server refuses it a wildcard (#536)', () => {
    const held = ['read:certificates', 'read:private_keys', 'write:csrs', 'delete:csrs', 'export:audit']
    const holds = (p) => held.includes(p)
    expect(apiKeyScopePermissions('read', holds, held)).toEqual(['read:certificates', 'read:private_keys'])
    expect(apiKeyScopePermissions('readwrite', holds, held)).toEqual(['read:certificates', 'read:private_keys', 'write:csrs'])
    expect(apiKeyScopePermissions('full', holds, held)).toEqual(held)
  })

  it('leaves out signing code, which only the key of a code signing profile does (#537)', () => {
    const held = ['read:certificates', 'sign:code_signing']
    expect(apiKeyScopePermissions('full', (p) => held.includes(p), held)).toEqual(['read:certificates'])
  })
})

describe('a key\'s scope in words', () => {
  const t = (key, o) => (o ? `${key} ${JSON.stringify(o)}` : key)

  it('names a preset, else the permissions by resource and action, never a raw scope', () => {
    expect(apiKeyScopeLabel(t, ['read:*'])).toBe('account.scopeReadOnly')
    expect(apiKeyScopeLabel(t, ['write:updates', 'read:instance', 'write:backups', 'read:settings'])).toBe('account.scopeInstance')
    expect(apiKeyScopeLabel(t, ['write:backups'])).toBe(
      'rbac.permissionOf {"resource":"rbac.categories.backups","actions":"groups.actions.write"}')
    expect(apiKeyScopeLabel(t, ['read:cas', 'delete:cas'])).toBe(
      'rbac.permissionOf {"resource":"rbac.categories.certificateAuthorities","actions":"groups.actions.read, groups.actions.delete"}')
  })

  it('never hides a wildcard in a long list', () => {
    const writes = ['cas', 'csrs', 'templates', 'ssh', 'truststore'].map((r) => `write:${r}`)
    expect(apiKeyScopeLabel(t, ['*', ...writes])).toContain('"resource":"rbac.anyResource","actions":"rbac.anyAction"')
    expect(apiKeyScopeLabel(t, ['read:*', ...writes])).toContain('"resource":"rbac.anyResource","actions":"groups.actions.read"')
  })

  it('starts a long list with its actions, so a full key does not read as a read-only one', () => {
    const reads = ['dashboard', 'certificates', 'cas', 'csrs', 'templates'].map((r) => `read:${r}`)
    const first = 'shell.bar.dashboard, rbac.categories.certificates, rbac.categories.certificateAuthorities, +2'
    expect(apiKeyScopeLabel(t, reads)).toBe(`groups.actions.read · ${first}`)
    expect(apiKeyScopeLabel(t, [...reads, 'delete:csrs', 'write:cas']))
      .toBe(`groups.actions.read, groups.actions.write, groups.actions.delete · ${first}`)
  })
})
