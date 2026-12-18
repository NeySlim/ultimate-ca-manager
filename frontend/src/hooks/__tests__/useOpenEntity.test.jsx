import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

// The session: permissions held on every CA, and those held on some CAs only (#464)
const session = vi.hoisted(() => ({ permissions: [], caScopes: {} }))
const openEntity = vi.fn()
const navigate = vi.fn()

vi.mock('react-router', async () => ({
  ...(await vi.importActual('react-router')),
  useNavigate: () => navigate,
}))
vi.mock('../../contexts', () => ({
  useInspector: () => ({ openEntity }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => session }))
vi.mock('..', async () => ({ usePermission: (await vi.importActual('../usePermission')).usePermission }))

import { useOpenEntity, useCanOpenEntity } from '../useOpenEntity'

const open = () => renderHook(() => useOpenEntity(), { wrapper: MemoryRouter }).result.current
const canOpen = () => renderHook(() => useCanOpenEntity(), { wrapper: MemoryRouter }).result.current

describe('useOpenEntity', () => {
  beforeEach(() => {
    session.permissions = ['read:cas', 'read:certificates', 'read:truststore']
    session.caScopes = {}
    openEntity.mockClear()
    navigate.mockClear()
  })

  it('opens the inspector', () => {
    expect(open()('ca', 5)).toBe(true)
    expect(openEntity).toHaveBeenCalledWith('ca', 5)
    expect(navigate).not.toHaveBeenCalled()
  })

  it('hands the control to refocus on close to the inspector', () => {
    const origin = document.createElement('button')
    open()('truststore', 3, { origin })
    expect(openEntity).toHaveBeenCalledWith('truststore', 3, { origin })
    expect(navigate).not.toHaveBeenCalled()
  })

  it('opens nothing the user cannot read', () => {
    session.permissions = ['read:cas']
    expect(open()('certificate', 8)).toBe(false)
    expect(openEntity).not.toHaveBeenCalled()
    open()('ca', 8)
    expect(openEntity).toHaveBeenCalledWith('ca', 8)
  })

  it('opens nothing without an id or for a type with no detail', () => {
    open()('certificate')
    open()('csr', 4)
    expect(openEntity).not.toHaveBeenCalled()
    expect(navigate).not.toHaveBeenCalled()
  })
})

describe('useOpenEntity for a reader limited to some CAs (#464)', () => {
  beforeEach(() => {
    session.permissions = []
    session.caScopes = { 'read:cas': [3], 'read:certificates': [3] }
    openEntity.mockClear()
  })

  it('opens a CA of its read:cas scope and no other', () => {
    expect(open()('ca', 3)).toBe(true)
    expect(openEntity).toHaveBeenCalledWith('ca', 3)
    openEntity.mockClear()
    expect(open()('ca', 4)).toBe(false)
    expect(openEntity).not.toHaveBeenCalled()
  })

  it('opens a certificate of a CA of its scope, and none of another CA', () => {
    const origin = document.createElement('button')
    expect(open()('certificate', 8, { caId: 3, origin })).toBe(true)
    // The CA is the check's, never the inspector's
    expect(openEntity).toHaveBeenCalledWith('certificate', 8, { origin })
    openEntity.mockClear()
    expect(open()('certificate', 9, { caId: 4 })).toBe(false)
    expect(openEntity).not.toHaveBeenCalled()
  })

  it('opens a certificate whose CA the caller does not give: the server answers within the scope', () => {
    expect(open()('certificate', 8)).toBe(true)
    expect(openEntity).toHaveBeenCalledWith('certificate', 8)
  })

  it('opens nothing without the read permission on any CA', () => {
    session.caScopes = { 'write:certificates': [3] }
    expect(open()('certificate', 8)).toBe(false)
    expect(open()('ca', 3)).toBe(false)
    expect(open()('truststore', 1)).toBe(false)
    expect(openEntity).not.toHaveBeenCalled()
  })

  it('says beforehand what it would open', () => {
    expect(canOpen()('ca', 3)).toBe(true)
    expect(canOpen()('ca', 4)).toBe(false)
    expect(canOpen()('certificate', 8)).toBe(true)
  })
})
