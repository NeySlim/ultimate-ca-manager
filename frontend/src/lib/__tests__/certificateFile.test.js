/** #474: what of a chosen or pasted file is sent to read a certificate, and what is refused before. */
import { describe, it, expect } from 'vitest'
import { MAX_FILE_BYTES, readCertificateInput, refusedFileName } from '../certificateFile'

const BODY = 'MIIBszCCAVmgAwIBAgIUQ2VydGlmaWNhdGVGaXJzdEJsb2NrMAoGCCqGSM49BAMC'
const block = (body = BODY) => `-----BEGIN CERTIFICATE-----\n${body}\n-----END CERTIFICATE-----`
const KEY = '-----BEGIN PRIVATE KEY-----\nMIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQg\n-----END PRIVATE KEY-----'
const enc = (s) => new TextEncoder().encode(s)

describe('refusedFileName', () => {
  it('refuses the containers of a private key, whatever the case', () => {
    expect(refusedFileName('bundle.p12')).toBe(true)
    expect(refusedFileName('Bundle.PFX')).toBe(true)
    expect(refusedFileName('server.key')).toBe(true)
    expect(refusedFileName('server.pem')).toBe(false)
    expect(refusedFileName('server.crt')).toBe(false)
    expect(refusedFileName('server.der')).toBe(false)
    expect(refusedFileName('')).toBe(false)
  })
})

describe('readCertificateInput', () => {
  it('sends the certificate of a PEM file that holds its key too, never the key', () => {
    const out = readCertificateInput({ bytes: enc(`${KEY}\n${block()}\n`) })
    expect(out).toEqual({ pem: `${block()}\n`, count: 1 })
    expect(out.pem).not.toContain('PRIVATE KEY')
  })

  it('takes the first of several certificates and counts them', () => {
    const second = block('MIIBtDCCAVqgAwIBAgIUU2Vjb25kQ2VydGlmaWNhdGVCbG9jazAKBggqhkjOPQQDAg==')
    const out = readCertificateInput({ text: `Bag Attributes\n${block()}\n${second}\n` })
    expect(out).toEqual({ pem: `${block()}\n`, count: 2 })
  })

  it('wraps a DER certificate in one PEM block', () => {
    const der = new Uint8Array([0x30, 0x82, 0x01, 0xb3, 0x30, 0x82])
    const out = readCertificateInput({ bytes: der })
    expect(out.count).toBe(1)
    expect(out.pem).toBe('-----BEGIN CERTIFICATE-----\nMIIBszCC\n-----END CERTIFICATE-----\n')
  })

  it('says when no certificate is found: a key alone, text, an empty paste', () => {
    expect(readCertificateInput({ text: KEY })).toEqual({ error: 'noCertificate' })
    expect(readCertificateInput({ text: 'hello' })).toEqual({ error: 'noCertificate' })
    expect(readCertificateInput({ text: '   ' })).toEqual({ error: 'noCertificate' })
    expect(readCertificateInput({ bytes: new Uint8Array([]) })).toEqual({ error: 'noCertificate' })
  })

  it('refuses a file larger than it reads', () => {
    expect(readCertificateInput({ bytes: new Uint8Array(MAX_FILE_BYTES + 1) })).toEqual({ error: 'tooLarge' })
  })
})
