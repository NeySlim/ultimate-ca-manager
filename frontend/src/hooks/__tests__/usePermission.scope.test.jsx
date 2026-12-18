/**
 * A permission held on some CAs only (#464): hasPermission stays "on every CA", canAny says
 * "somewhere", canOnCa answers for one CA. The session is the contract the server writes.
 */
import { describe, it, expect, vi } from 'vitest'
import { renderHook } from '@testing-library/react'
import { apiContract } from '../../test/apiContract'

const auth = vi.hoisted(() => ({ value: {} }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => auth.value }))

import { usePermission } from '../usePermission'

const session = apiContract('auth_verify_scoped')

function rights(value) {
  auth.value = value
  return renderHook(() => usePermission()).result.current
}

describe('usePermission and the CA scope of the session', () => {
  it('a permission held on some CAs is not held on every CA', () => {
    const can = rights({ permissions: session.permissions, caScopes: session.ca_scopes })
    expect(can.hasPermission('read:certificates')).toBe(false)
    expect(can.canWrite('certificates')).toBe(false)
    expect(can.canAny('read:certificates')).toBe(true)
    expect(can.canAny('write:certificates')).toBe(true)
    expect(can.canAny('delete:certificates')).toBe(false)
  })

  it('canOnCa answers for the CAs of the scope only', () => {
    const can = rights({ permissions: session.permissions, caScopes: session.ca_scopes })
    expect(can.canOnCa('read:certificates', 3)).toBe(true)
    expect(can.canOnCa('read:certificates', 5)).toBe(true)
    expect(can.canOnCa('write:certificates', 3)).toBe(true)
    expect(can.canOnCa('write:certificates', 5)).toBe(false)
    expect(can.canOnCa('write:certificates', '3')).toBe(true)
    expect(can.canOnCa('read:certificates', 4)).toBe(false)
    expect(can.canOnCa('read:certificates', null)).toBe(false)
  })

  it('a permission held on every CA covers any CA, and no CA at all', () => {
    const can = rights({ permissions: ['read:certificates', 'read:templates'], caScopes: { 'write:certificates': [3] } })
    expect(can.canOnCa('read:certificates', 99)).toBe(true)
    expect(can.canOnCa('read:certificates', null)).toBe(true)
    expect(can.canOnCa('read:templates', 99)).toBe(true)
  })

  it('an administrator and a wildcard hold everything everywhere', () => {
    expect(rights({ permissions: ['*'] }).canOnCa('delete:certificates', 7)).toBe(true)
    expect(rights({ permissions: ['write:*'] }).canOnCa('write:certificates', 7)).toBe(true)
    expect(rights({ permissions: ['write:*'] }).canAny('write:certificates')).toBe(true)
  })

  it('scopeOf: null on every CA, the CA ids otherwise, empty when not held', () => {
    const can = rights({ permissions: ['read:templates'], caScopes: session.ca_scopes })
    expect(can.scopeOf('read:templates')).toBeNull()
    expect(can.scopeOf('read:certificates')).toEqual([3, 5])
    expect(can.scopeOf('delete:certificates')).toEqual([])
  })

  it('write:cas holds read:cas on every CA, a limited read:cas beside it included (#504)', () => {
    for (const held of [['write:cas'], ['write:*']]) {
      const can = rights({ permissions: held, caScopes: { 'read:cas': [3] } })
      expect(can.hasPermission('read:cas')).toBe(true)
      expect(can.canOnCa('read:cas', 9)).toBe(true)
      expect(can.scopeOf('read:cas')).toBeNull()
    }
    const other = rights({ permissions: ['write:certificates', 'delete:cas'], caScopes: { 'read:cas': [3] } })
    expect(other.hasPermission('read:cas')).toBe(false)
    expect(other.scopeOf('read:cas')).toEqual([3])
    expect(rights({ permissions: ['write:certificates'] }).hasPermission('read:certificates')).toBe(false)
  })

  it('a session without ca_scopes reads as before', () => {
    const can = rights({ permissions: ['read:certificates'] })
    expect(can.canAny('write:certificates')).toBe(false)
    expect(can.canOnCa('write:certificates', 3)).toBe(false)
    expect(can.canOnCa('read:certificates', 3)).toBe(true)
  })
})
