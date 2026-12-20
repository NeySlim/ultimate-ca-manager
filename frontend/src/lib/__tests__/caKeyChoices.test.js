/**
 * The CA keys, signature schemes, durations and horizon warnings the full creation form and the
 * PKI setup assistant share: one computation, so the assistant never offers what the form refuses.
 */
import { describe, it, expect } from 'vitest'
import { CA_KEY_CHOICES, caKeyLabel } from '../policyAlgorithms'
import {
  VALIDITY_YEAR_PRESETS, allowedCaKeys, caSchemeChoices, pastProfileHorizon, rsaShortPastHorizon,
} from '../caKeyChoices'

const labels = (keys) => keys.map(([a, s]) => caKeyLabel(a, s))
const OPEN = { allowedKeyTypes: null, fips: false, fipsKeys: null, mldsa: true, pqStandalone: false }

describe('allowedCaKeys', () => {
  it('offers every CA key of the registry when nothing restricts', () => {
    expect(allowedCaKeys(OPEN)).toEqual(CA_KEY_CHOICES)
  })

  it('keeps only the listed key types, in registry order', () => {
    expect(labels(allowedCaKeys({ ...OPEN, allowedKeyTypes: ['EC-P384', 'RSA-4096'] }))).toEqual(['RSA-4096', 'EC-P384'])
  })

  it('drops what FIPS mode does not approve (Brainpool, EdDSA and ML-DSA without the module list)', () => {
    const got = labels(allowedCaKeys({ ...OPEN, fips: true }))
    expect(got).toContain('RSA-3072')
    expect(got).toContain('EC-P256')
    expect(got.some((l) => /^EC-BP|^ED|^ML-DSA/.test(l))).toBe(false)
  })

  it('follows the server module list in FIPS mode when it names one', () => {
    expect(labels(allowedCaKeys({ ...OPEN, fips: true, fipsKeys: ['RSA-3072', 'ML-DSA-65'] }))).toEqual(['RSA-3072', 'ML-DSA-65'])
  })

  it('drops ML-DSA on a build without it', () => {
    expect(labels(allowedCaKeys({ ...OPEN, mldsa: false })).some((l) => l.startsWith('ML-DSA'))).toBe(false)
  })

  it('drops a post-quantum key under pqStandalone (hybrid pairs only)', () => {
    const got = labels(allowedCaKeys({ ...OPEN, pqStandalone: true }))
    expect(got.some((l) => l.startsWith('ML-DSA'))).toBe(false)
    expect(got).toContain('RSA-3072')
  })

  it('answers nothing when the policies leave nothing', () => {
    expect(allowedCaKeys({ ...OPEN, allowedKeyTypes: [] })).toEqual([])
  })
})

describe('caSchemeChoices', () => {
  it('offers PKCS#1 v1.5 then PSS for a software RSA key', () => {
    expect(caSchemeChoices({ pssAvailable: true, allowedSchemes: null })).toEqual(['pkcs1v15', 'pss'])
  })

  it('keeps PSS alone under a profile that imposes it', () => {
    expect(caSchemeChoices({ pssAvailable: true, allowedSchemes: ['rsa_pss'] })).toEqual(['pss'])
  })

  it('leaves nothing when the profile imposes PSS and the key store cannot sign it', () => {
    expect(caSchemeChoices({ pssAvailable: false, allowedSchemes: ['rsa_pss'] })).toEqual([])
  })

  it('keeps PKCS#1 v1.5 alone where PSS cannot be signed', () => {
    expect(caSchemeChoices({ pssAvailable: false, allowedSchemes: null })).toEqual(['pkcs1v15'])
  })
})

describe('durations and horizons', () => {
  it('lists the years the form offers', () => {
    expect(VALIDITY_YEAR_PRESETS).toEqual([1, 2, 3, 5, 10, 15, 20])
  })

  it('warns for RSA below 3072 bits that outlives 2030, not for RSA-3072', () => {
    expect(rsaShortPastHorizon('RSA-2048', 20 * 365)).toBe(true)
    expect(rsaShortPastHorizon('RSA-3072', 20 * 365)).toBe(false)
    expect(rsaShortPastHorizon('EC-P256', 20 * 365)).toBe(false)
    expect(rsaShortPastHorizon('RSA-2048', NaN)).toBe(false)
  })

  it('warns past a profile horizon by more than a day', () => {
    expect(pastProfileHorizon('2000-01-01', 365)).toBe(true)
    expect(pastProfileHorizon('9999-12-31', 365)).toBe(false)
    expect(pastProfileHorizon(null, 365)).toBe(false)
  })
})
