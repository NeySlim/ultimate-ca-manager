/**
 * What a CA creation may offer, shared by the full form and the PKI setup assistant: the keys the
 * policies, the profile, FIPS and the build leave, the signature schemes, the durations in years,
 * and the two horizon warnings. One computation, so the assistant never offers what the form refuses.
 */
import { CA_KEY_CHOICES, caKeyLabel, isAllowed } from './policyAlgorithms'
import { findAlgorithm, isPostQuantum, isUsable } from './keyAlgorithms'

export const VALIDITY_YEAR_PRESETS = [1, 2, 3, 5, 10, 15, 20]

// ANSSI PG-083 accepts RSA below 3072 bits until the end of 2030, ETSI TS 119 312 until the end of 2026
const SHORT_RSA_BITS = 3072
const SHORT_RSA_HORIZON = Date.UTC(2031, 0, 1)

/** The software CA keys ([algo, size] of the registry) allowed by policies and profile, usable on this server. */
export function allowedCaKeys({ allowedKeyTypes = null, fips = false, fipsKeys = null, mldsa = true, pqStandalone = false } = {}) {
  return CA_KEY_CHOICES.filter(([algo, size]) => {
    const label = caKeyLabel(algo, size)
    return isAllowed(allowedKeyTypes, label)
      && isUsable(findAlgorithm(label), { fips, fipsKeys, mldsa })
      && !(pqStandalone && isPostQuantum(label))
  })
}

/** The RSA signature schemes left by the profile, PSS only where the key store signs it (`pssAvailable` implies RSA). */
export function caSchemeChoices({ pssAvailable = false, allowedSchemes = null } = {}) {
  return [
    ...(isAllowed(allowedSchemes, 'rsa_pkcs1v15') ? ['pkcs1v15'] : []),
    ...(pssAvailable && isAllowed(allowedSchemes, 'rsa_pss') ? ['pss'] : []),
  ]
}

/** An RSA key below 3072 bits whose CA would outlive the end of 2030. */
export function rsaShortPastHorizon(label, days) {
  const row = findAlgorithm(label)
  return row?.family === 'RSA' && row.bits < SHORT_RSA_BITS
    && Number.isFinite(days) && Date.now() + days * 86400000 >= SHORT_RSA_HORIZON
}

/** A CA that would outlive the date its profile accepts its key until, by more than a day. */
export function pastProfileHorizon(horizon, days) {
  return Boolean(horizon) && Number.isFinite(days)
    && Date.now() + days * 86400000 > Date.parse(horizon) + 86400000
}
