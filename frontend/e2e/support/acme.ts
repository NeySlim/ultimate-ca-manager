import { createPrivateKey, generateKeyPairSync, sign, type KeyObject } from 'node:crypto'
import type { APIRequestContext } from '@playwright/test'

// A minimal RFC 8555 client: an ES256 account key, JWS requests, the flow of an order whose
// authorizations the server holds valid already (an auto-approved local domain)

const b64u = (data: Buffer | string) => Buffer.from(data).toString('base64url')

export class AcmeClient {
  private key: KeyObject
  private jwk: Record<string, string>
  private nonce = ''
  kid = ''

  constructor(private request: APIRequestContext, private origin: string) {
    const { privateKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' })
    this.key = createPrivateKey(privateKey.export({ format: 'pem', type: 'pkcs8' }))
    const { kty, crv, x, y } = privateKey.export({ format: 'jwk' }) as Record<string, string>
    this.jwk = { kty, crv, x, y }
  }

  /** The URL of a directory entry on the origin the test reaches (the server takes it, RFC 8555 §6.4). */
  private local(url: string) {
    return `${this.origin}${new URL(url).pathname}`
  }

  async directory() {
    const r = await this.request.get(`${this.origin}/acme/directory`)
    if (!r.ok()) throw new Error(`ACME directory: HTTP ${r.status()}`)
    return r.json()
  }

  private async freshNonce(dir: Record<string, string>) {
    const r = await this.request.head(this.local(dir.newNonce))
    this.nonce = r.headers()['replay-nonce']
  }

  /** A JWS POST (payload null: POST-as-GET); the answer's nonce is kept for the next one. */
  async post(url: string, payload: unknown) {
    const target = this.local(url)
    const header = { alg: 'ES256', nonce: this.nonce, url: target, ...(this.kid ? { kid: this.kid } : { jwk: this.jwk }) }
    const protectedB64 = b64u(JSON.stringify(header))
    const payloadB64 = payload === null ? '' : b64u(JSON.stringify(payload))
    const signature = sign('sha256', Buffer.from(`${protectedB64}.${payloadB64}`), { key: this.key, dsaEncoding: 'ieee-p1363' })
    const r = await this.request.post(target, {
      headers: { 'Content-Type': 'application/jose+json' },
      data: JSON.stringify({ protected: protectedB64, payload: payloadB64, signature: b64u(signature) }),
    })
    this.nonce = r.headers()['replay-nonce'] || this.nonce
    const type = r.headers()['content-type'] || ''
    const body = type.includes('json') ? await r.json() : await r.text()
    if (!r.ok()) throw new Error(`ACME ${new URL(target).pathname}: HTTP ${r.status()} ${JSON.stringify(body)}`)
    return { body, location: r.headers().location }
  }

  /** Account, order for `domain`, finalization with `csr` (DER); the issued chain in PEM. */
  async issue(domain: string, email: string, csr: Buffer) {
    const dir = await this.directory()
    await this.freshNonce(dir)
    const account = await this.post(dir.newAccount, { termsOfServiceAgreed: true, contact: [`mailto:${email}`] })
    this.kid = account.location
    const order = await this.post(dir.newOrder, { identifiers: [{ type: 'dns', value: domain }] })
    if (order.body.status !== 'ready') throw new Error(`ACME order not ready: ${JSON.stringify(order.body)}`)
    let state = (await this.post(order.body.finalize, { csr: b64u(csr) })).body
    for (let i = 0; state.status !== 'valid' && i < 20; i += 1) {
      if (state.status === 'invalid') throw new Error(`ACME order invalid: ${JSON.stringify(state)}`)
      await new Promise((r) => setTimeout(r, 500))
      state = (await this.post(order.location, null)).body
    }
    const chain = await this.post(state.certificate, null)
    return { accountUrl: this.kid, orderUrl: order.location as string, chain: chain.body as string }
  }
}
