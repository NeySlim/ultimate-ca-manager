/** The key usage a certificate gets when none is asked for, as backend cert_profiles and leaf_key_usage settle it. */
import { describe, expect, it } from 'vitest'
import { appliedKeyUsages } from '../appliedUsages'

const S = 'digitalSignature'

describe('appliedKeyUsages', () => {
  it.each([
    ['a TLS server on RSA', { certType: 'server', family: 'RSA' }, [S, 'keyEncipherment']],
    ['a TLS server on an EC key: no key transport', { certType: 'server', family: 'EC' }, [S]],
    ['a TLS server on ML-DSA', { certType: 'server', family: 'ML-DSA' }, [S]],
    ['a client', { certType: 'client', family: 'RSA' }, [S]],
    ['S/MIME on RSA', { certType: 'email', family: 'RSA', email: true }, [S, 'nonRepudiation', 'keyEncipherment']],
    ['S/MIME on EC encrypts by agreement', { certType: 'email', family: 'EC', email: true }, [S, 'nonRepudiation', 'keyAgreement']],
    ['the template first, whatever its case', { certType: 'server', family: 'RSA', templateUsages: ['NONREPUDIATION'] }, ['nonRepudiation']],
    ['no agreement on RSA, a signature left', { certType: 'server', family: 'RSA', templateUsages: ['keyAgreement'] }, [S]],
    ['no CA bit from a template: the type stands', { certType: 'server', family: 'RSA', templateUsages: ['keyCertSign'] }, [S, 'keyEncipherment']],
    ['a key not known yet: nothing said', { certType: 'server', family: undefined }, []],
  ])('%s', (_, given, expected) => {
    expect(appliedKeyUsages(given)).toEqual(expected)
  })
})
