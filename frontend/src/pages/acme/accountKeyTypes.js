/** The key types of an account UCM holds at a CA, as their lists write them. */
import { isPostQuantum } from '../../lib/keyAlgorithms'

const NAMES = { ES256: 'ECDSA P-256 (ES256)', ES384: 'ECDSA P-384 (ES384)', RS256: 'RSA 2048 (RS256)' }

/**
 * Options for the types the server accepts (`account_key_types` of the client settings), the three classical
 * ones until it has answered. *current* stays listed when the server no longer accepts it.
 */
export function accountKeyOptions(types, current, t) {
  const accepted = types?.length ? types : Object.keys(NAMES)
  const shown = [...Object.keys(NAMES).filter((k) => accepted.includes(k)), ...accepted.filter((k) => !NAMES[k])]
  if (current && !shown.includes(current)) shown.push(current)
  return shown.map((value) => ({
    value, label: NAMES[value] || (isPostQuantum(value) ? t('acme.accountKeyPostQuantum', { name: value }) : value),
  }))
}
