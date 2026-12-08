/** #474: what of a chosen or pasted file is sent to read a certificate, and what is refused before. */
import { describe, it, expect } from 'vitest'
import { MAX_FILE_BYTES, readCertificateInput, refusedFileName } from '../certificateFile'

const BODY = 'MIIBszCCAVmgAwIBAgIUQ2VydGlmaWNhdGVGaXJzdEJsb2NrMAoGCCqGSM49BAMC'
const block = (body = BODY) => `-----BEGIN CERTIFICATE-----\n${body}\n-----END CERTIFICATE-----`
const KEY = '-----BEGIN PRIVATE KEY-----\nMIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQg\n-----END PRIVATE KEY-----'
const enc = (s) => new TextEncoder().encode(s)
const der = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))
// Throwaway EC and RSA material generated for this test only
const DER = {
  certificate: 'MIIBGDCBv6ADAgECAgEBMAoGCCqGSM49BAMCMBYxFDASBgNVBAMMC2Rlci5leGFtcGxlMB4XDTI2MDEwMTAwMDAwMFoXDTI2MDEwMjAwMDAwMFowFjEUMBIGA1UEAwwLZGVyLmV4YW1wbGUwWTATBgcqhkjOPQIBBggqhkjOPQMBBwNCAARvW9q+iIJW4DN8c2P1gXaYa4YdPfMHlU16Wx6igQeKAAAkuqWHGk21yEmNa3QDf3IDbOsuTEXEBjKvkJYWrNXyMAoGCCqGSM49BAMCA0gAMEUCIH6G7lHJEVciUL4GZa6B0oHeIOnZtudydgzpgvM/uwuiAiEA10GlnixMiqrBIL3P2fwmj8DfYkqFhYIOJmLbbMy8skU=',
  pkcs8: 'MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgPSH235DITqDPF/WENSVSces/DdxSLpBcsQl6gy4CdHihRANCAARvW9q+iIJW4DN8c2P1gXaYa4YdPfMHlU16Wx6igQeKAAAkuqWHGk21yEmNa3QDf3IDbOsuTEXEBjKvkJYWrNXy',
  sec1: 'MHcCAQEEID0h9t+QyE6gzxf1hDUlUnHrPw3cUi6QXLEJeoMuAnR4oAoGCCqGSM49AwEHoUQDQgAEb1vavoiCVuAzfHNj9YF2mGuGHT3zB5VNelseooEHigAAJLqlhxpNtchJjWt0A39yA2zrLkxFxAYyr5CWFqzV8g==',
  pkcs1: 'MIICXAIBAAKBgQCZyfZ2MCp2y5fMIjN1mQBdbjZnQcfUyGfHAySlO75ENh3sSJVI98KrxJv7k0k4ESld8t6Ru/hN9fmj8c1H6UD2zAD3Zig/smsB5emQa6yBtadA8VUpnnk6cMW3urivkOgaSEtmwXwUM54KodHe7378RZIYkGh1lY3Poy0++qpG9wIDAQABAoGAYCsROfsIstzBgd9pOoKA3ewLjSpvYbooWyS2B7WCV3lX4OfKoqR8UZlSyVDjGnJw4dT8JTncHjRQ9ZpBelR8UGA40ivaqGoFRze2rZncE+86vvNSNGN030AYPGSqtHWApu7WL13kgUJO+3Gzk+aBQEyxudJ9GXnQEC47kanwiIECQQDI48O8ucsVYXTAZ3spMYgZZU5eTi289tKO2Xqa1Qj+j545/yGwUsusGrxWuhFcwhdNZ/zJtfqi8bJwS1nL9DcXAkEAw/peOOYzuBMgP7HZY3PBVRqkfagS/t+NJNpCBCwaztTKRFylsI0sJunNZVKPuxvmnmzOlCsnNkOMlksG5HZbIQJBAI5pAGp6n2ARzU1UTnf+WAgAzBSIgV4S72M7AvJeEVk8gKOGnOA9YYspDNjCYOqL4S8Lh6WK7xmyE5gNoqO2BZMCQCHNhYL68eDGK8HQw1ZMGQS827Jw0xXzKT06CDkAAn+6ZEj2Uf3p27u6iBr56qCzZ0vcKKWV6+WIMS+bMU0mvQECQCtIYI+uUEgh20FwaSq+drN/O+i3bxMoKxu0FBZXAfaW15aQvlwGLxPL8iXNbHVXGmpwubBB4Vj91y8F6Fs5CV8=',
  pkcs12: 'MIIC1gIBAzCCAowGCSqGSIb3DQEHAaCCAn0EggJ5MIICdTCCAnEGCSqGSIb3DQEHAaCCAmIEggJeMIICWjCCAX8GCyqGSIb3DQEMCgEDoIIBNDCCATAGCiqGSIb3DQEJFgGgggEgBIIBHDCCARgwgb+gAwIBAgIBATAKBggqhkjOPQQDAjAWMRQwEgYDVQQDDAtkZXIuZXhhbXBsZTAeFw0yNjAxMDEwMDAwMDBaFw0yNjAxMDIwMDAwMDBaMBYxFDASBgNVBAMMC2Rlci5leGFtcGxlMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEb1vavoiCVuAzfHNj9YF2mGuGHT3zB5VNelseooEHigAAJLqlhxpNtchJjWt0A39yA2zrLkxFxAYyr5CWFqzV8jAKBggqhkjOPQQDAgNIADBFAiB+hu5RyRFXIlC+BmWugdKB3iDp2bbncnYM6YLzP7sLogIhANdBpZ4sTIqqwSC9z9n8Jo/A32JKhYWCDiZi22zMvLJFMTgwEQYJKoZIhvcNAQkUMQQeAgB4MCMGCSqGSIb3DQEJFTEWBBRLuprmOlQfgoiefDJMt4IqmU1Z/zCB1AYLKoZIhvcNAQwKAQGggYowgYcCAQAwEwYHKoZIzj0CAQYIKoZIzj0DAQcEbTBrAgEBBCA9IfbfkMhOoM8X9YQ1JVJx6z8N3FIukFyxCXqDLgJ0eKFEA0IABG9b2r6IglbgM3xzY/WBdphrhh098weVTXpbHqKBB4oAACS6pYcaTbXISY1rdAN/cgNs6y5MRcQGMq+Qlhas1fIxODARBgkqhkiG9w0BCRQxBB4CAHgwIwYJKoZIhvcNAQkVMRYEFEu6muY6VB+CiJ58Mky3giqZTVn/MEEwMTANBglghkgBZQMEAgEFAAQgvz+hpJmlKp+eS/QYidbcMd5vtg6Dutz/2Qq9zhOAjcAECMFa49Vyuz7oAgIIAA==',
  request: 'MIHPMHgCAQAwFjEUMBIGA1UEAwwLZGVyLmV4YW1wbGUwWTATBgcqhkjOPQIBBggqhkjOPQMBBwNCAARvW9q+iIJW4DN8c2P1gXaYa4YdPfMHlU16Wx6igQeKAAAkuqWHGk21yEmNa3QDf3IDbOsuTEXEBjKvkJYWrNXyoAAwCgYIKoZIzj0EAwIDRwAwRAIgJS7241XJjynodpfGOvVWabOf7jr+afb7ZD/WNFzGqBoCIHIIprB1oZBgD+WS1DUJO6dzcw+mBMHNct/ZfPJBxWvk',
}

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
    const out = readCertificateInput({ bytes: der(DER.certificate) })
    expect(out.count).toBe(1)
    expect(out.pem).toBe(`-----BEGIN CERTIFICATE-----\n${DER.certificate.match(/.{1,64}/g).join('\n')}\n-----END CERTIFICATE-----\n`)
  })

  it('never sends a DER file that is not a certificate: keys, PKCS#12, request, cut-off certificate', () => {
    for (const name of ['pkcs8', 'sec1', 'pkcs1', 'pkcs12', 'request']) {
      expect(readCertificateInput({ bytes: der(DER[name]) }), name).toEqual({ error: 'noCertificate' })
    }
    const cut = der(DER.certificate).subarray(0, 200)
    expect(readCertificateInput({ bytes: cut })).toEqual({ error: 'noCertificate' })
    expect(readCertificateInput({ bytes: new Uint8Array([0x30, 0x82, 0x01, 0xb3, 0x30, 0x82]) })).toEqual({ error: 'noCertificate' })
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
