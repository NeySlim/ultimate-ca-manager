import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer, type Server, type Socket } from 'node:net'
import { networkInterfaces, tmpdir } from 'node:os'
import { join } from 'node:path'
import { TLSSocket } from 'node:tls'
import { test, expect, uid } from './support/fixtures'

// #496: the SSL Checker and discovery read a certificate behind SMTP STARTTLS, from a local fake
// mail server. With SHOTS on, the pictures go to stdout (base64) between markers; off in the suite.
const SHOTS = false
const shoot = async (page, name: string) => {
  if (!SHOTS) return
  const png = (await page.screenshot({ scale: 'css' })).toString('base64')
  console.log(`SHOT-BEGIN ${name}\n${png}\nSHOT-END ${name}`)
}

const CN = 'mail.e2e.test'

/** A self-signed certificate and its key, made by openssl, else by Python's cryptography. */
function selfSigned() {
  const dir = mkdtempSync(join(tmpdir(), 'ucm-e2e-starttls-'))
  try {
    try {
      execFileSync('openssl', ['req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes',
        '-subj', `/CN=${CN}`, '-days', '30', '-keyout', join(dir, 'key.pem'), '-out', join(dir, 'cert.pem')], { stdio: 'ignore' })
    } catch {
      execFileSync(process.env.UCM_PYTHON || 'python3', ['-c', `
import datetime, sys
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
key = ec.generate_private_key(ec.SECP256R1())
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, '${CN}')])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30)).sign(key, hashes.SHA256()))
open(sys.argv[1], 'wb').write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
open(sys.argv[2], 'wb').write(cert.public_bytes(serialization.Encoding.PEM))
`, join(dir, 'key.pem'), join(dir, 'cert.pem')])
    }
    return { key: readFileSync(join(dir, 'key.pem')), cert: readFileSync(join(dir, 'cert.pem')) }
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

/** A mail server that greets, offers STARTTLS after EHLO, then hands the connection to TLS. */
async function fakeSmtp(): Promise<{ server: Server, port: number, received: string[] }> {
  const { key, cert } = selfSigned()
  const received: string[] = []
  const server = createServer((socket: Socket) => {
    socket.on('error', () => {})
    let buffer = ''
    const onData = (chunk: Buffer) => {
      buffer += chunk.toString('latin1')
      let at
      while ((at = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, at).replace(/\r$/, '')
        buffer = buffer.slice(at + 1)
        received.push(line)
        if (/^EHLO /i.test(line)) socket.write('250-mail.e2e.test\r\n250-SIZE 10240000\r\n250 STARTTLS\r\n')
        else if (/^STARTTLS$/i.test(line)) {
          socket.removeListener('data', onData)
          socket.write('220 2.0.0 Ready to start TLS\r\n', () => {
            const tls = new TLSSocket(socket, { isServer: true, key, cert })
            tls.on('error', () => {})
          })
          return
        } else socket.end('502 5.5.1 not expected\r\n')
      }
    }
    socket.on('data', onData)
    socket.write('220 mail.e2e.test ESMTP\r\n')
  })
  await new Promise<void>((resolve) => server.listen(0, '0.0.0.0', resolve))
  return { server, port: (server.address() as { port: number }).port, received }
}

// The checker refuses loopback: the fake server is reached on this host's own network address
const ownAddress = () => Object.values(networkInterfaces()).flat()
  .find((i) => i && i.family === 'IPv4' && !i.internal && !i.address.startsWith('169.254.'))?.address

test('the SSL Checker reads a certificate behind SMTP STARTTLS', async ({ page, api: _signedIn }) => {
  const address = ownAddress()
  test.skip(!address, 'no network address besides loopback: the checker refuses loopback')
  const smtp = await fakeSmtp()
  try {
    await page.goto('/tools?tab=ssl-checker')
    await page.getByRole('textbox', { name: 'Hosts', exact: true }).fill(`${address}:${smtp.port}`)
    const protocol = page.getByRole('combobox', { name: 'Protocol', exact: true })
    await expect(protocol).toHaveValue('auto')
    await protocol.selectOption('smtp')
    await page.getByRole('button', { name: 'Check SSL' }).click()
    const used = page.locator('.row', { has: page.locator('dt', { hasText: /^Protocol$/ }) }).locator('dd')
    await expect(used).toHaveText('SMTP (STARTTLS)', { timeout: 20_000 })
    await expect(page.getByText(CN).first()).toBeVisible()
    await used.scrollIntoViewIfNeeded()
    expect(smtp.received[0]).toMatch(/^EHLO \S+$/)
    expect(smtp.received.slice(1)).toEqual(['STARTTLS'])
    await shoot(page, 'ssl-checker-smtp-starttls')
  } finally {
    smtp.server.close()
  }
})

test('a discovery analysis with the SMTP protocol finds the certificate and shows its protocol', async ({ page, api }) => {
  const smtp = await fakeSmtp()
  const name = uid('mail')
  try {
    await page.goto('/discovery')
    await page.getByRole('button', { name: 'New analysis…' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'New analysis' })
    await dialog.getByLabel('Name', { exact: true }).fill(name)
    await dialog.getByLabel('Range').fill('127.0.0.1')
    await dialog.getByLabel('Ports', { exact: true }).fill(String(smtp.port))
    await dialog.getByLabel('Protocol', { exact: true }).selectOption('smtp')
    await shoot(page, 'discovery-profile-protocol')
    await dialog.getByRole('button', { name: 'Create' }).click()
    await expect(dialog).toBeHidden()

    const profile = (await api.get('/discovery/profiles')).find((p) => p.name === name)
    expect(profile.protocol).toBe('smtp')
    const { scan_run_id: runId } = await api.post(`/discovery/profiles/${profile.id}/scan`, {})
    await expect.poll(async () => (await api.get(`/discovery/runs/${runId}`)).status, { timeout: 30_000 }).toBe('completed')
    const found = (await api.get(`/discovery?profile_id=${profile.id}&per_page=50`)).items
      .find((c) => c.port === smtp.port && !c.sni_hostname)
    expect(found.scan_error).toBeFalsy()
    expect(found.protocol).toBe('smtp')

    await page.goto(`/discovery?tab=discovered`)
    await page.getByRole('main').getByRole('searchbox').fill(CN)
    const row = page.getByRole('main').getByRole('row').filter({ hasText: `127.0.0.1:${smtp.port}` })
    await row.getByRole('button').first().click()
    const dock = page.locator('#inspector')
    await expect(dock.locator('.row', { has: page.locator('dt', { hasText: /^Protocol$/ }) }).locator('dd')).toHaveText('SMTP (STARTTLS)')
    await shoot(page, 'discovery-found-smtp-starttls')
  } finally {
    smtp.server.close()
  }
})
