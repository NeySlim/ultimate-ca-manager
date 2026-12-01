import type { Api } from './api'

/** The pseudo-PEM Smart Import wraps a binary PKCS#12 in (SmartImport.jsx buildContent). */
export const p12Content = (der: Buffer) => `-----BEGIN PKCS12-----\n${der.toString('base64')}\n-----END PKCS12-----`

/** What the server reads in a PKCS#12 opened with `password`: its certificates and its keys. */
export async function readPkcs12(api: Api, der: Buffer, password: string) {
  const { status, body } = await api.call('POST', '/import/analyze', { content: p12Content(der), password }, false)
  const objects = (status === 200 ? body.data.objects : []) as any[]
  return {
    status,
    subjects: objects.filter((o) => o.type === 'certificate' && !o.error).map((o) => o.subject as string),
    keys: objects.filter((o) => o.type === 'private_key' && !o.error).length,
  }
}
