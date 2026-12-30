/**
 * The SSL Checker adds a check to the list it shows when asked (#480): new hosts at the end, a host
 * already listed checked again in its own row, a row the stop leaves unchecked keeping its result.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import en from '../../i18n/locales/en.json'
import { apiContract } from '../../test/apiContract'

const i18n = vi.hoisted(() => ({ en: null }))
vi.mock('react-i18next', () => {
  const lookup = (key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), i18n.en)
  const t = (key, opts) => {
    const vars = typeof opts === 'object' && opts ? opts : {}
    let template = lookup(key)
    if (template == null && vars.count !== undefined) template = lookup(`${key}_${vars.count === 1 ? 'one' : 'other'}`)
    if (typeof template !== 'string') return key
    return template.replace(/\{\{(\w+)\}\}/g, (_m, name) => (vars[name] ?? `{{${name}}}`))
  }
  return { useTranslation: () => ({ t, i18n: { language: 'en' } }), Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }
})
i18n.en = en

const calls = vi.hoisted(() => ({ check: null, download: null, importCert: null }))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false, isDesktop: true }),
}))
vi.mock('../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }) }))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({ hasPermission: (p) => ['admin:system', 'write:certificates'].includes(p) }),
}))
vi.mock('../../lib/utils', async (importOriginal) => ({ ...(await importOriginal()), downloadBlob: (...args) => calls.download(...args) }))
vi.mock('../../services', () => ({
  toolsService: { checkSsl: (...args) => calls.check(...args) },
  certificatesService: { import: (...args) => calls.importCert(...args) },
  truststoreService: { add: vi.fn() },
}))

import CertificateToolsPage from '../CertificateToolsPage'

const CHECK = apiContract('tools_check_ssl')
const t = en.tools
// Each answer names its issuer after the round, to tell a row checked again from one kept
const issuerFor = vi.hoisted(() => ({ round: 1 }))
const answerFor = (hostname, port) => ({
  data: { ...CHECK, hostname, port, subject: { commonName: hostname }, issuer: { commonName: `Issuer round ${issuerFor.round}` } },
})
const table = () => screen.getByRole('region', { name: t.batchResults })
const rows = () => [...table().querySelectorAll('tbody > tr[data-host]')]
const hosts = () => rows().map((r) => r.dataset.host)
const outcome = () => document.querySelector('#test-result-ssl-checker')
const keep = () => screen.queryByLabelText(t.keepResults)
const status = () => document.querySelector('.settings-actions [role="status"]')

function run(text) {
  fireEvent.change(screen.getByLabelText(t.hosts), { target: { value: text } })
  fireEvent.click(screen.getByText(t.checkSSL))
}
async function firstList() {
  render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
  run('one.example.com\ntwo.example.com')
  await waitFor(() => expect(outcome()).toHaveTextContent('2 of 2 checked'))
  issuerFor.round = 2
}

beforeEach(() => {
  issuerFor.round = 1
  calls.download = vi.fn()
  calls.importCert = vi.fn().mockResolvedValue({ data: {} })
  calls.check = vi.fn(({ hostname, port }) => Promise.resolve(answerFor(hostname, port)))
})

describe('SSL Checker: keep the current results', () => {
  it('is offered only once a list of results exists, unchecked', async () => {
    render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
    expect(keep()).toBeNull()
    run('one.example.com\ntwo.example.com')
    await waitFor(() => expect(outcome()).toHaveTextContent('2 of 2 checked'))
    expect(keep()).not.toBeChecked()
  })

  it('replaces the list when left unchecked, as before', async () => {
    await firstList()
    run('three.example.com\nfour.example.com')
    await waitFor(() => expect(outcome()).toHaveTextContent('2 of 2 checked'))
    expect(hosts()).toEqual(['three.example.com:443', 'four.example.com:443'])
  })

  it('adds new hosts at the end and checks a listed one again in its own row, never twice', async () => {
    await firstList()
    fireEvent.click(keep())
    run('three.example.com\nONE.example.com.\nthree.example.com')
    await waitFor(() => expect(outcome()).toHaveTextContent('3 of 3 checked'))
    expect(hosts()).toEqual(['one.example.com:443', 'two.example.com:443', 'three.example.com:443'])
    expect(rows()[0]).toHaveTextContent('Issuer round 2')
    expect(rows()[1]).toHaveTextContent('Issuer round 1')
    expect(rows()[2]).toHaveTextContent('Issuer round 2')
    expect(calls.check.mock.calls.slice(2).map(([body]) => body.hostname)).toEqual(['three.example.com', 'one.example.com'])
    // The row listed keeps its name; the repeat typed in this round is one, the listed host none
    expect(screen.getByText('1 repeated line removed.')).toBeInTheDocument()
  })

  it('checks a single host through the list when kept', async () => {
    await firstList()
    fireEvent.click(keep())
    run('three.example.com')
    await waitFor(() => expect(outcome()).toHaveTextContent('3 of 3 checked'))
    expect(hosts()).toEqual(['one.example.com:443', 'two.example.com:443', 'three.example.com:443'])
    expect(screen.queryByText(t.sslCheckResult)).toBeNull()
  })

  it('counts the progress on the hosts of this round only', async () => {
    await firstList()
    fireEvent.click(keep())
    const pending = []
    calls.check = vi.fn(({ hostname, port }) => new Promise((resolve) => { pending.push(() => resolve(answerFor(hostname, port))) }))
    run('three.example.com\nfour.example.com')
    await waitFor(() => expect(pending).toHaveLength(2))
    expect(status()).toHaveTextContent('Checking: 0 of 2 done, at most ~15 s left')
    pending[0]()
    await waitFor(() => expect(status()).toHaveTextContent('Checking: 1 of 2 done, at most ~15 s left'))
    pending[1]()
    await waitFor(() => expect(outcome()).toHaveTextContent('4 of 4 checked'))
  })

  it('keeps the earlier result of a listed row the stop leaves unchecked', async () => {
    await firstList()
    fireEvent.click(keep())
    const pending = []
    calls.check = vi.fn(({ hostname, port }) => new Promise((resolve) => { pending.push(() => resolve(answerFor(hostname, port))) }))
    run('three.example.com\nfour.example.com\nfive.example.com\nsix.example.com\ntwo.example.com\nseven.example.com')
    await waitFor(() => expect(pending).toHaveLength(4))
    fireEvent.click(screen.getByRole('button', { name: t.batchStop }))
    pending.forEach((answer) => answer())
    await waitFor(() => expect(status()).toHaveTextContent('Stopped: 4 of 6 checked'))
    expect(rows()[1]).toHaveTextContent(t.certificateOk)
    expect(rows()[1]).toHaveTextContent('Issuer round 1')
    expect(hosts()[6]).toBe('seven.example.com:443')
    expect(rows()[6]).toHaveTextContent(t.stateNotChecked)
    expect(outcome()).toHaveTextContent('6 of 7 checked')
  })

  it('gives a row checked again a fresh panel, the others keeping theirs', async () => {
    await firstList()
    const open = (i) => fireEvent.click(within(rows()[i]).getByRole('button', { name: /example\.com/ }))
    open(0)
    open(1)
    fireEvent.click(within(document.getElementById('tool-ssl-row-0')).getByLabelText(t.includeChain))
    fireEvent.click(within(document.getElementById('tool-ssl-row-1')).getByLabelText(t.includeChain))
    fireEvent.click(keep())
    run('one.example.com\nthree.example.com')
    await waitFor(() => expect(outcome()).toHaveTextContent('3 of 3 checked'))
    // Rows stay open by host; the one checked again starts over, the other keeps its choice
    expect(within(document.getElementById('tool-ssl-row-0')).getByLabelText(t.includeChain)).not.toBeChecked()
    expect(within(document.getElementById('tool-ssl-row-0')).getByText('Issuer round 2')).toBeInTheDocument()
    expect(within(document.getElementById('tool-ssl-row-1')).getByLabelText(t.includeChain)).toBeChecked()
  })
})
