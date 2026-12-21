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

import { connectionTest, CONNECTION_TEST_FAILED, failureText, isConnectionTestFailure, testFailureReason } from '../connectionTest'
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

describe('failureText', () => {
  const tr = (key, opts = {}) => {
    const table = {
      'connectionTest.reasons.unreachable': 'UNREACHABLE.',
      'connectionTest.reasons.record_create_failed': 'REFUSED.',
      'connectionTest.reasons.failed': 'FAILED.',
      'connectionTest.answer': 'Answer: {{message}}',
    }
    const text = table[key] ?? opts.defaultValue ?? key
    return text.replace('{{message}}', opts.message ?? '')
  }
  const failure = (reason, message, details = {}) => {
    const e = new Error(message)
    e.data = { type: CONNECTION_TEST_FAILED, details: { reason, ...details } }
    return e
  }

  it('says the reason from the table, then the answer as received', () => {
    expect(failureText(tr, failure('unreachable', 'No route'))).toBe('UNREACHABLE. Answer: No route')
  })

  it('reads the provider message of a refused record rather than the sentence around it', () => {
    const e = failure('record_create_failed', 'Could not create the test record: zone gone', { provider_message: 'zone gone' })
    expect(failureText(tr, e)).toBe('REFUSED. Answer: zone gone')
  })

  it('falls back to the generic sentence for an unknown code, never shows the code', () => {
    const text = failureText(tr, failure('brand_new_code', 'odd'))
    expect(text).toBe('FAILED. Answer: odd')
    expect(text).not.toContain('brand_new_code')
  })

  it('leaves any other error as its message', () => {
    expect(failureText(tr, new Error('Network down'))).toBe('Network down')
  })

  it('has every reason in the ten languages', () => {
    const { readFileSync } = require('node:fs')
    const { join } = require('node:path')
    for (const code of ['de', 'en', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']) {
      const ct = JSON.parse(readFileSync(join(__dirname, '..', '..', 'i18n', 'locales', `${code}.json`), 'utf8')).connectionTest
      for (const r of ['unreachable', 'timeout', 'tls', 'auth', 'secret_unreadable', 'record_create_failed', 'record_delete_failed', 'failed']) {
        expect(ct.reasons[r]?.trim(), `${code}.${r}`).toBeTruthy()
      }
      expect(ct.answer).toContain('{{message}}')
    }
  })
})
