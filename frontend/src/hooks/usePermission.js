/**
 * Permission Hook - Check user permissions
 */
import { useAuth } from '../contexts/AuthContext'

// A permission held whenever the other one is (backend auth.unified.IMPLIED_BY)
const IMPLIED_BY = { 'read:cas': 'write:cas' }

/** Whether a list of permissions gives `required`: *, read:* and an implied permission included. */
export function permits(permissions, required) {
  if (!required) return true
  if (!permissions || permissions.length === 0) return false

  // Full admin access
  if (permissions.includes('*')) return true

  // Exact match
  if (permissions.includes(required)) return true

  // Check category wildcard (read:* matches read:cas)
  if (required.includes(':')) {
    const [category] = required.split(':')
    if (permissions.includes(`${category}:*`)) return true
  }

  // write:cas is held on every CA, so it reads every CA too (#504), as the server answers
  const impliedBy = IMPLIED_BY[required]
  return impliedBy ? permits(permissions, impliedBy) : false
}

export function usePermission() {
  const { permissions, user, caScopes } = useAuth()

  /**
   * Check if user has a specific permission
   * Supports wildcards: *, read:*, write:*
   */
  const hasPermission = (required) => permits(permissions, required)

  /**
   * Convenience methods for common permission checks
   */
  const canRead = (resource) => hasPermission(`read:${resource}`)
  const canWrite = (resource) => hasPermission(`write:${resource}`)
  const canDelete = (resource) => hasPermission(`delete:${resource}`)
  const isAdmin = () => !!permissions?.includes('*')

  // CA ids where `required` is held on some CAs only (#464): never wider than the session says
  const limitedTo = (required) => {
    const ids = caScopes && Array.isArray(caScopes[required]) ? caScopes[required] : []
    return ids.map(Number).filter(Number.isInteger)
  }
  /** Held on every CA (null), or the CA ids it covers (empty: not held). */
  const scopeOf = (required) => (hasPermission(required) ? null : limitedTo(required))
  /** Held on every CA or on at least one: what shows a menu, a route or a page's action. */
  const canAny = (required) => hasPermission(required) || limitedTo(required).length > 0
  /** Held on CA `caId`; an object of no known CA is for a holder on every CA only. */
  const canOnCa = (required, caId) => {
    if (hasPermission(required)) return true
    const id = caId === null || caId === undefined || caId === '' ? NaN : Number(caId)
    return Number.isInteger(id) && limitedTo(required).includes(id)
  }

  return {
    hasPermission,
    canRead,
    canWrite,
    canDelete,
    isAdmin,
    canAny,
    canOnCa,
    scopeOf,
    permissions,
    // Who is signed in: a rule tied to the requester (dual control) compares account ids
    username: user?.username,
    userId: user?.id ?? null,
  }
}
