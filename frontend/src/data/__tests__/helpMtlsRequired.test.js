/**
 * The help on mTLS Required mode in its five languages names every HTTPS client it refuses
 * without a certificate, as the HTTP protocol port serves only CRL, OCSP, AIA and plain SCEP.
 */
import { describe, it, expect } from 'vitest'
import { helpContent } from '../helpContent'
import { helpGuides } from '../helpGuides'

const strings = (node, out = []) => {
  if (typeof node === 'string') out.push(node)
  else if (Array.isArray(node)) node.forEach((n) => strings(n, out))
  else if (node && typeof node === 'object' && Object.getPrototypeOf(node) === Object.prototype) {
    Object.entries(node).forEach(([k, v]) => { if (k !== 'icon') strings(v, out) })
  }
  return out
}

describe('mTLS Required help', () => {
  it.each(['en', 'fr', 'es', 'ru', 'zh'])('in %s, names the TSA, CEP/CES and the SSH routes', async (lang) => {
    const text = lang === 'en'
      ? strings([helpContent.security, helpGuides.security]).join('\n')
      : strings((await import(`../help/${lang}/security.js`)).default).join('\n')
    for (const word of ['TSA', 'CEP/CES', 'Kerberos', '/ssh/krl', '/ssh/setup']) expect(text, word).toContain(word)
  })
})
