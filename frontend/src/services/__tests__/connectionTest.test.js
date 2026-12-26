/**
 * Connection tests answer one contract: 200 with data.success true is a pass, a failed test is a 400
 * problem `urn:ucm:problem:connection-test-failed`. A 2xx that still says success: false (an older
 * node during an HA upgrade) is a failure all the same, with the server's message.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'

const post = vi.hoisted(() => vi.fn())
vi.mock('../apiClient', async () => {
  const actual = await vi.importActual('../apiClient')
  return { ...actual, apiClient: { ...actual.apiClient, post, get: vi.fn() } }
})

import i18next from 'i18next'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { connectionTest, CONNECTION_TEST_FAILED, isConnectionTestFailure, testFailureReason, failureText, REASON_CODES } from '../connectionTest'
import { hsmService } from '../hsm.service'
import { acmeService } from '../acme.service'
import { databaseService } from '../database.service'
import { deployService } from '../deploy.service'
import { settingsService } from '../settings.service'
import { reportsService } from '../reports.service'
import { opnsenseService } from '../opnsense.service'
import { scepService } from '../scep.service'
import { mscaService } from '../msca.service'
import { adConnectorsService } from '../adConnectors.service'
import { ssoService } from '../sso.service'

// A hook that returns a function has it run as teardown: return nothing
beforeEach(() => { post.mockReset() })

describe('connectionTest', () => {
  it('rejects a 2xx that says success: false, with the message of the server', async () => {
    const run = connectionTest(async () => ({ data: { success: false, message: 'x' } }))
    const error = await run().catch((e) => e)
    expect(error).toBeInstanceOf(Error)
    expect(error.message).toBe('x')
    expect(error.data.type).toBe(CONNECTION_TEST_FAILED)
    expect(error.data.details.reason).toBe('failed')
    expect(isConnectionTestFailure(error)).toBe(true)
  })

  it('lets a pass and an answer without a verdict through, untouched', async () => {
    const pass = { data: { success: true, message: 'ok' }, message: 'ok' }
    await expect(connectionTest(async () => pass)()).resolves.toBe(pass)
    const mapping = { data: { found: false, message: 'User not found' } }
    await expect(connectionTest(async () => mapping)()).resolves.toBe(mapping)
  })

  it('falls back to the top message, then a generic text, when the verdict has none', async () => {
    await expect(connectionTest(async () => ({ data: { success: false }, message: 'top' }))()).rejects.toThrow('top')
    await expect(connectionTest(async () => ({ data: { success: false } }))()).rejects.toThrow('Connection test failed')
  })

  it('leaves a 400 problem as the client raised it: details.servers stays readable', async () => {
    const refused = Object.assign(new Error('No domain controller answered'), {
      status: 400,
      data: { type: CONNECTION_TEST_FAILED, message: 'No domain controller answered',
        details: { reason: 'unreachable', servers: [{ server: 'dc1', success: false, message: 'timed out' }] },
        data: { success: false, message: 'No domain controller answered' } },
    })
    post.mockRejectedValue(refused)
    const error = await adConnectorsService.test({}).catch((e) => e)
    expect(error).toBe(refused)
    expect(error.data.details.servers[0].server).toBe('dc1')
    expect(isConnectionTestFailure(error)).toBe(true)
    expect(testFailureReason(error)).toBe('unreachable')
  })

  it('tells a refused body (about:blank) apart from a failed test', () => {
    expect(isConnectionTestFailure({ status: 400, data: { type: 'about:blank', message: 'bad' } })).toBe(false)
    expect(testFailureReason({ status: 400, data: { type: 'about:blank' } })).toBe(null)
    expect(isConnectionTestFailure(null)).toBe(false)
  })

  it('keeps the method\'s own `this`', async () => {
    const service = { base: '/x', run: connectionTest(async function () { return { data: { success: true, at: this.base } } }) }
    await expect(service.run()).resolves.toEqual({ data: { success: true, at: '/x' } })
  })
})

// The twenty routes of the contract, each through its service method
const routes = [
  ['hsm provider', () => hsmService.testProvider(1)],
  ['acme proxy', () => acmeService.testProxyConnection({ url: 'https://acme.test/dir' })],
  ['dns provider', () => acmeService.testDnsProvider(1)],
  ['acme domain', () => acmeService.testDomainAccess('example.test')],
  ['database', () => databaseService.testConnection('postgresql://db/ucm')],
  ['deploy target', () => deployService.testTarget(1)],
  ['email', () => settingsService.testEmail('a@example.test')],
  ['webhook', () => settingsService.testWebhook(1)],
  ['syslog', () => settingsService.testSyslog()],
  ['report', () => reportsService.sendTest('expiring', 'a@example.test')],
  ['opnsense', () => opnsenseService.test({ host: 'fw' })],
  ['intune connection', () => scepService.testIntuneConnection({})],
  ['intune app', () => scepService.testIntuneApp({})],
  ['msca saved', () => mscaService.test(1, {})],
  ['msca inline', () => mscaService.testInline({})],
  ['msca admin channel', () => mscaService.testAdminChannel(1, {})],
  ['ad saved', () => adConnectorsService.testSaved(1)],
  ['ad form', () => adConnectorsService.test({})],
  ['sso provider', () => ssoService.testProvider(1)],
  ['sso mapping', () => ssoService.testMapping(1, 'alice')],
]

describe('every connection test route', () => {
  it.each(routes)('%s: a 200 that says success: false is an error with its message', async (_name, call) => {
    post.mockResolvedValue({ data: { success: false, message: 'x' } })
    await expect(call()).rejects.toThrow('x')
  })

  it.each(routes)('%s: a pass resolves', async (_name, call) => {
    post.mockResolvedValue({ data: { success: true, message: 'ok' } })
    await expect(call()).resolves.toBeTruthy()
  })

  it('leaves the sign-in test, which reports a verdict later, unwrapped', async () => {
    post.mockResolvedValue({ data: { success: false, test_id: 't' } })
    await expect(ssoService.startSignInTest(1)).resolves.toEqual({ data: { success: false, test_id: 't' } })
  })
})

// --- one table puts a failure's details.reason in words ---

const LOCALES = ['de', 'en', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const locale = (code) => JSON.parse(readFileSync(join(__dirname, '..', '..', 'i18n', 'locales', `${code}.json`), 'utf8'))

async function translator(lng) {
  const i18n = i18next.createInstance()
  await i18n.init({ lng, fallbackLng: 'en', resources: { en: { translation: locale('en') }, fr: { translation: locale('fr') } } })
  return i18n.t.bind(i18n)
}

const failedTest = (message, reason) => Object.assign(new Error(message), {
  status: 400, data: { type: CONNECTION_TEST_FAILED, message, details: reason === undefined ? {} : { reason } },
})
const refused = (message, details) => Object.assign(new Error(message), {
  status: 400, data: { type: 'about:blank', message, ...(details ? { details } : {}) },
})

describe('failureText', () => {
  it('says each reason in words, the server\'s message after Answer:, never the raw code', async () => {
    const t = await translator('en')
    const said = {
      unreachable: 'The server could not be reached.',
      timeout: 'The server did not answer in time.',
      tls: 'The TLS connection failed (certificate or protocol).',
      auth: 'The credentials were refused.',
      secret_unreadable: 'A saved secret cannot be read on this node.',
      record_create_failed: 'The provider refused to create the test record.',
      record_delete_failed: 'The test record was created but could not be deleted.',
      failed: 'The test failed.',
      loopback_blocked: 'This address is on this machine (loopback). Turn on "Allow loopback ACME CA" in the settings of “Public certificates” to use a CA hosted here.',
      forbidden_target: 'This address is a cloud metadata endpoint and cannot be used.',
      not_https: 'The directory URL must start with https://.',
    }
    for (const [reason, text] of Object.entries(said)) {
      expect(failureText(t, failedTest('Connection refused', reason)), reason).toBe(`${text} Answer: Connection refused`)
    }
  })

  it('reads an unknown or missing code of a test as failed, the message kept', async () => {
    const t = await translator('en')
    expect(failureText(t, failedTest('boom', 'quantum_flux'))).toBe('The test failed. Answer: boom')
    expect(failureText(t, failedTest('boom'))).toBe('The test failed. Answer: boom')
    expect(failureText(t, failedTest('', 'timeout'))).toBe('The server did not answer in time.')
  })

  it('adds no Answer: for the server\'s default label, which says nothing more', async () => {
    const t = await translator('en')
    expect(failureText(t, failedTest('Connection test failed', 'timeout'))).toBe('The server did not answer in time.')
    expect(failureText(t, failedTest('Connection test failed'))).toBe('The test failed.')
  })

  it('puts a typed refusal in words, and leaves any other refusal as the server wrote it', async () => {
    const t = await translator('en')
    expect(failureText(t, refused('URL is on this machine', { reason: 'loopback_blocked', field: 'url' })))
      .toBe('This address is on this machine (loopback). Turn on "Allow loopback ACME CA" in the settings of “Public certificates” to use a CA hosted here. Answer: URL is on this machine')
    expect(failureText(t, refused('Set a password', { reason: 'backup_password_required' }))).toBe('Set a password')
    expect(failureText(t, refused('Provider not found'))).toBe('Provider not found')
    expect(failureText(t, new Error('Network Error'))).toBe('Network Error')
  })

  it('speaks the reader\'s language, the answer as it came', async () => {
    const t = await translator('fr')
    expect(failureText(t, failedTest('Connection refused', 'unreachable'))).toBe('Le serveur est injoignable. Réponse\u00a0: Connection refused')
    expect(failureText(t, refused('x', { reason: 'loopback_blocked' }))).toContain('«\u00a0Autoriser une AC ACME en boucle locale\u00a0»')
  })

  it('has every code in words in the ten languages, and no word for a code it does not know', () => {
    for (const code of LOCALES) {
      const block = locale(code).connectionTest
      expect(Object.keys(block.reasons).sort(), code).toEqual([...REASON_CODES].sort())
      for (const reason of REASON_CODES) expect(block.reasons[reason]?.trim(), `${code}.${reason}`).toBeTruthy()
      expect(block.answer, code).toContain('{{message}}')
    }
    expect(locale('fr').acme.allowLoopbackUpstream).toBe('Autoriser une AC ACME en boucle locale')
  })
})
