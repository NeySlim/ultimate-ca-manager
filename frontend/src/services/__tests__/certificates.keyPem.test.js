/** The key for the clipboard (#534): one whole PEM block, else an error that says so; never what came instead. */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const post = vi.hoisted(() => vi.fn())
vi.mock('../apiClient', async () => ({ ...(await vi.importActual('../apiClient')), apiClient: { post } }))
vi.mock('i18next', () => ({ default: { t: (key) => key } }))

import { certificatesService } from '../certificates.service'

const block = (label, body = 'c2VjcmV0c2VjcmV0\nc2VjcmV0') => `-----BEGIN ${label}-----\n${body}\n-----END ${label}-----\n`

describe('certificatesService.exportKeyPem', () => {
  beforeEach(() => post.mockReset())

  it.each([
    ['PKCS#8', block('PRIVATE KEY')], ['RSA', block('RSA PRIVATE KEY')], ['encrypted', block('ENCRYPTED PRIVATE KEY')],
    ['CRLF', block('PRIVATE KEY').replaceAll('\n', '\r\n')], ['no last line end', block('PRIVATE KEY').trimEnd()],
    ['encrypted the old way', block('EC PRIVATE KEY', 'Proc-Type: 4,ENCRYPTED\nDEK-Info: AES-256-CBC,00FF\n\nc2VjcmV0')],
  ])('gives the key as it came: %s', async (_name, key) => {
    post.mockResolvedValue(key)
    expect(await certificatesService.exportKeyPem(9)).toBe(key)
    expect(post).toHaveBeenCalledWith('/certificates/9/export', { format: 'key' })
  })

  it('gives the key alone where its curve comes before it', async () => {
    post.mockResolvedValue(block('EC PARAMETERS', 'BggqhkjOPQMBBw==') + block('EC PRIVATE KEY'))
    expect(await certificatesService.exportKeyPem(9)).toBe(block('EC PRIVATE KEY'))
  })

  it.each([
    ['a page', '<!DOCTYPE html><html><body>Sign in to the proxy</body></html>'], ['JSON', { data: {} }], ['nothing', ''], ['no body', undefined],
    ['a certificate', block('CERTIFICATE')], ['a public key', block('PUBLIC KEY')], ['a cut key', block('PRIVATE KEY').slice(0, 50)],
    ['an empty key', '-----BEGIN PRIVATE KEY-----\n-----END PRIVATE KEY-----\n'],
    ['two ends that differ', block('PRIVATE KEY').replace('END PRIVATE', 'END RSA PRIVATE')],
    ['a page inside', block('PRIVATE KEY', '<p>error</p>')],
  ])('refuses %s', async (_name, answer) => {
    post.mockResolvedValue(answer)
    await expect(certificatesService.exportKeyPem(9)).rejects.toThrow('acme.copyKeyNotReceived')
  })
})
