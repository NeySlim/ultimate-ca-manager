/**
 * The certificates of a checked host list (#480): one PEM per host in a ZIP read back by fflate,
 * names unique whatever the case, and an import plan that sends each certificate once.
 */
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, describe, it, expect, vi } from 'vitest'
import { unzipSync, strFromU8 } from 'fflate'
import { apiContract } from '../../../test/apiContract'
import { buildZip, importPlan, zipFiles } from '../sslBatchZip'

const CHECK = apiContract('tools_check_ssl')
const [LEAF, INTER, ROOT] = CHECK.chain
const fakePem = (tag) => `-----BEGIN CERTIFICATE-----\n${btoa(tag)}\n-----END CERTIFICATE-----\n`
const leafOf = (cn, extra = {}) => ({ ...LEAF, subject: { commonName: cn }, pem: fakePem(cn), fingerprints: { sha256: `fp-${cn}` }, ...extra })
const host = (hostname, port = 443, leaf = leafOf(hostname), rest = [INTER, ROOT]) => ({
  hostname, port, state: 'ok', data: { ...CHECK, hostname, port, pem: leaf.pem, chain: [leaf, ...rest] },
})
const all = (...granted) => ({ hasPermission: (p) => granted.includes(p) })

describe('zipFiles', () => {
  it('names each host host_port.pem and holds its certificate alone', () => {
    const files = zipFiles([host('one.example.com'), host('two.example.com', 8443), { hostname: 'down.example.com', port: 443, state: 'error' }], false)
    expect(files.map((f) => f.name)).toEqual(['one.example.com_443.pem', 'two.example.com_8443.pem'])
    expect(files[0].text).toBe(fakePem('one.example.com'))
  })

  it('holds the bundle of the single download with the chain: certificate, intermediates, never the root', () => {
    const [file] = zipFiles([host('one.example.com')], true)
    expect(file.name).toBe('one.example.com_443-fullchain.pem')
    expect(file.text).toBe(fakePem('one.example.com') + INTER.pem)
  })

  it('gives a name that would collide, case ignored, a numbered suffix', () => {
    // Two IPv6 addresses whose colons both read as one underscore, and a case-only difference
    const files = zipFiles([host('2001:db8::1'), host('2001:db8:1'), host('ex*AMPLE.com'), host('ex_ample.com')], true)
    expect(files.map((f) => f.name)).toEqual([
      '2001_db8_1_443-fullchain.pem', '2001_db8_1_443-2-fullchain.pem', 'ex_AMPLE.com_443-fullchain.pem', 'ex_ample.com_443-2-fullchain.pem',
    ])
  })

  it('builds a ZIP fflate reads back, one entry per file', async () => {
    const files = zipFiles([host('one.example.com'), host('two.example.com')], false)
    const entries = unzipSync(await buildZip(files))
    expect(Object.keys(entries)).toEqual(['one.example.com_443.pem', 'two.example.com_443.pem'])
    expect(strFromU8(entries['two.example.com_443.pem'])).toBe(fakePem('two.example.com'))
  })
})

describe('the ZIP the server imports back (contracts/ssl_batch_zip.json, read by test_smart_import_archive.py)', () => {
  afterEach(() => vi.useRealTimers())

  it('is what this page builds from the checked hosts', async () => {
    const contract = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', '..', '..', 'contracts', 'ssl_batch_zip.json'), 'utf8'))
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 0, 1, 12, 0, 0))  // local time, as a ZIP writes it
    const zip = await buildZip(zipFiles([host('one.example.com', 443, LEAF), host('two.example.com', 8443, LEAF)], true))
    expect(btoa(String.fromCharCode(...zip))).toBe(contract.zip)
  })
})

describe('importPlan', () => {
  it('sends a certificate two hosts serve once, each host keeping its row', () => {
    const shared = leafOf('www.example.com')
    const plan = importPlan([host('a.example.com', 443, shared), host('b.example.com', 443, shared)], { includeChain: false, ...all('write:certificates') })
    expect(plan.sends).toHaveLength(1)
    expect(plan.rows.map((r) => [r.host, r.send, r.sameAs])).toEqual([['a.example.com:443', 0, undefined], ['b.example.com:443', 0, 'a.example.com:443']])
  })

  it('sends a CA of the chain two hosts present once, and counts the hosts', () => {
    const plan = importPlan([host('a.example.com'), host('b.example.com')], { includeChain: true, ...all('write:certificates', 'write:truststore') })
    expect(plan.sends.map((s) => s.cert.subject.commonName)).toEqual(['a.example.com', 'Example Issuing CA', 'Example Root CA', 'b.example.com'])
    expect(plan.trusted.map((c) => [c.cert.subject.commonName, c.hosts])).toEqual([
      ['Example Issuing CA', ['a.example.com:443', 'b.example.com:443']], ['Example Root CA', ['a.example.com:443', 'b.example.com:443']],
    ])
  })

  it('sends no chain without write:truststore', () => {
    const plan = importPlan([host('a.example.com')], { includeChain: true, ...all('write:certificates') })
    expect(plan.sends).toHaveLength(1)
    expect(plan.trusted).toEqual([])
  })

  it('sends neither a served CA certificate nor its chain without write:cas', () => {
    const ca = leafOf('Served CA', { is_ca: true })
    const plan = importPlan([host('ca.example.com', 443, ca), host('b.example.com')], { includeChain: true, ...all('write:certificates', 'write:truststore') })
    expect(plan.rows[0]).toMatchObject({ host: 'ca.example.com:443', blocked: true })
    expect(plan.sends.map((s) => s.cert.subject.commonName)).toEqual(['b.example.com', 'Example Issuing CA', 'Example Root CA'])
    expect(plan.trusted.every((c) => c.hosts.length === 1)).toBe(true)
  })
})
