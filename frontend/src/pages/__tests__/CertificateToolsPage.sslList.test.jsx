/**
 * The SSL Checker on a list of hosts (#480): read before any check, checked a few at a time
 * (#531) through the single-host route, stoppable, summed up in one row per host that opens onto its result.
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

const calls = vi.hoisted(() => ({ check: null, download: null, error: null }))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: calls.error }),
  useMobile: () => ({ isMobile: false, isTablet: false, isDesktop: true }),
}))
vi.mock('../../hooks', () => ({ useClipboard: () => ({ copy: vi.fn() }) }))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({ hasPermission: (p) => ['admin:system', 'write:certificates'].includes(p) }),
}))
vi.mock('../../lib/utils', async (importOriginal) => ({ ...(await importOriginal()), downloadBlob: (...args) => calls.download(...args) }))
vi.mock('../../services', () => ({
  toolsService: { checkSsl: (...args) => calls.check(...args) },
  certificatesService: { import: vi.fn() },
  truststoreService: { add: vi.fn() },
}))

import CertificateToolsPage from '../CertificateToolsPage'

const CHECK = apiContract('tools_check_ssl')
const t = en.tools
const answerFor = (hostname, port) => ({ data: { ...CHECK, hostname, port, subject: { commonName: hostname } } })
const refused = (message) => Object.assign(new Error(message), { status: 400 })
const table = () => screen.getByRole('region', { name: t.batchResults })
const rows = () => [...table().querySelectorAll('tbody > tr[data-host]')]
// The outcome line once the list is through
const progress = () => document.querySelector('.settings-actions [role="status"]')
const through = (checked, total) => waitFor(() => expect(document.querySelector('#test-result-ssl-checker')).toHaveTextContent(`${checked} of ${total} checked`))

const SIX = ['one', 'two', 'three', 'four', 'five', 'six'].map((name) => `${name}.example.com`)
// Checks that answer when told to, in the order they were sent
function held() {
  const pending = []
  calls.check = vi.fn(({ hostname, port }) => new Promise((resolve) => {
    const { data } = answerFor(hostname, port)
    pending.push({ answer: () => resolve({ data: { ...data, issuer: { commonName: `CA of ${hostname}` } } }) })
  }))
  return pending
}

function open(text) {
  render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText(t.hosts), { target: { value: text } })
  fireEvent.click(screen.getByText(t.checkSSL))
}

beforeEach(() => {
  calls.download = vi.fn()
  calls.error = vi.fn()
  calls.check = vi.fn(({ hostname, port }) => (hostname === 'down.example.com'
    ? Promise.reject(refused('Connection refused by down.example.com:443'))
    : Promise.resolve(answerFor(hostname, port))))
})

describe('SSL Checker: a list of hosts', () => {
  it('checks each host through the single-host route', async () => {
    open('one.example.com\ndown.example.com\n[2001:db8::1]:8443')
    await through(3, 3)
    expect(calls.check.mock.calls.map(([body]) => body)).toEqual([
      { hostname: 'one.example.com', port: 443, protocol: 'auto' }, { hostname: 'down.example.com', port: 443, protocol: 'auto' },
      { hostname: '2001:db8::1', port: 8443, protocol: 'auto' },
    ])
    expect(rows().map((r) => r.dataset.host)).toEqual(['one.example.com:443', 'down.example.com:443', '[2001:db8::1]:8443'])
    expect(rows()[0]).toHaveTextContent(t.certificateOk)
    expect(rows()[0]).toHaveTextContent('Example Issuing CA')
    expect(rows()[1]).toHaveTextContent(t.stateFailed)
    expect(rows()[1]).toHaveTextContent('Connection refused by down.example.com:443')
    expect(document.querySelector('#test-result-ssl-checker')).toHaveTextContent('3 of 3 checked · 1 failed · 0 with issues')
    expect(screen.queryByText(t.sslCheckResult)).toBeNull()
  })

  it('opens a row onto its full result, with a download of its own', async () => {
    open('one.example.com\ntwo.example.com')
    await through(2, 2)
    fireEvent.click(within(rows()[1]).getByRole('button', { name: /two\.example\.com/ }))
    expect(rows()[1].querySelector('button')).toHaveAttribute('aria-expanded', 'true')
    const detail = document.getElementById('tool-ssl-row-1')
    expect(within(detail).getByText(t.sslCheckResult)).toBeInTheDocument()
    fireEvent.click(within(detail).getByRole('button', { name: /^Download / }))
    expect(calls.download.mock.calls[0][1]).toBe('two.example.com.pem')
    fireEvent.click(within(rows()[0]).getByRole('button', { name: /one\.example\.com/ }))
    const first = document.getElementById('tool-ssl-row-0')
    fireEvent.click(within(first).getByLabelText(t.includeChain))
    expect(within(detail).getByLabelText(t.includeChain)).not.toBeChecked()
  })

  it('stops before the next host, the ones under way finishing (#531)', async () => {
    const pending = held()
    open(SIX.join('\n'))
    await waitFor(() => expect(pending).toHaveLength(4))
    expect(progress()).toHaveTextContent('Checking: 0 of 6 done, at most ~30 s left')
    fireEvent.click(screen.getByRole('button', { name: t.batchStop }))
    expect(progress()).toHaveTextContent('Stopping after the hosts under way: 0 of 6 done, at most ~15 s left')
    expect(screen.getByRole('button', { name: t.batchStop })).toBeDisabled()
    pending.forEach((check) => check.answer())
    await screen.findByText(t.batchStopped.replace('{{done}}', '4').replace('{{total}}', '6'))
    expect(calls.check).toHaveBeenCalledTimes(4)
    for (const i of [0, 1, 2, 3]) expect(rows()[i]).toHaveTextContent(t.certificateOk)
    for (const i of [4, 5]) expect(rows()[i]).toHaveTextContent(t.stateNotChecked)
    expect(screen.queryByRole('button', { name: t.batchStop })).toBeNull()
  })

  it('waits out a rate limit and checks the same host again', async () => {
    let limited = 0
    calls.check = vi.fn(({ hostname, port }) => {
      if (hostname === 'two.example.com' && limited++ === 0) {
        return Promise.reject(Object.assign(new Error('Too many requests'), { status: 429, retryAfter: 0.05 }))
      }
      return Promise.resolve(answerFor(hostname, port))
    })
    open('one.example.com\ntwo.example.com\nthree.example.com')
    await through(3, 3)
    expect(calls.check.mock.calls.filter(([body]) => body.hostname === 'two.example.com')).toHaveLength(2)
    expect(calls.check).toHaveBeenCalledTimes(4)
    expect(rows()[1]).toHaveTextContent(t.certificateOk)
  })

  it.each([429, 503])('stops while it waits to try a host again (%i), the host left unchecked', async (status) => {
    calls.check = vi.fn(({ hostname, port }) => (hostname === 'two.example.com'
      ? Promise.reject(Object.assign(new Error('Later'), { status, retryAfter: 30 }))
      : Promise.resolve(answerFor(hostname, port))))
    open('one.example.com\ntwo.example.com\nthree.example.com')
    await waitFor(() => expect(calls.check).toHaveBeenCalledTimes(3))
    fireEvent.click(screen.getByRole('button', { name: t.batchStop }))
    await screen.findByText(t.batchStopped.replace('{{done}}', '2').replace('{{total}}', '3'), {}, { timeout: 2000 })
    expect(calls.check).toHaveBeenCalledTimes(3)
    expect(rows()[1]).toHaveTextContent(t.stateNotChecked)
  })

  it('checks no further host once the page is left mid-list', async () => {
    const pending = held()
    const view = render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
    fireEvent.change(screen.getByLabelText(t.hosts), { target: { value: SIX.join('\n') } })
    fireEvent.click(screen.getByText(t.checkSSL))
    await waitFor(() => expect(pending).toHaveLength(4))
    view.unmount()
    pending.forEach((check) => check.answer())
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(calls.check).toHaveBeenCalledTimes(4)
  })

  it('keeps the results in the order of the list, whichever host answers first (#531)', async () => {
    const pending = held()
    open(SIX.join('\n'))
    await waitFor(() => expect(pending).toHaveLength(4))
    pending[3].answer()
    await waitFor(() => expect(pending).toHaveLength(5))
    pending[4].answer()
    await waitFor(() => expect(pending).toHaveLength(6))
    for (const i of [5, 2, 1, 0]) pending[i].answer()
    await through(6, 6)
    expect(rows().map((r) => r.dataset.host)).toEqual(SIX.map((host) => `${host}:443`))
    rows().forEach((row, i) => expect(row).toHaveTextContent(`CA of ${SIX[i]}`))
  })

  it('names the lines it cannot check and checks nothing', () => {
    open('one.example.com\nhttp://plain.example.com\nhost:99999')
    const notice = document.querySelector('.notice.bad')
    expect(notice).toHaveTextContent(t.targetsInvalid)
    expect(notice).toHaveTextContent(`Line 2 (http://plain.example.com): ${t.targetBadScheme}`)
    expect(notice).toHaveTextContent(`Line 3 (host:99999): ${t.targetBadPort}`)
    expect(calls.check).not.toHaveBeenCalled()
  })

  it('checks any number of hosts, started in the order given (#480)', async () => {
    const hosts = Array.from({ length: 30 }, (_, i) => `h${i}.example.com`)
    open(hosts.join('\n'))
    await through(30, 30)
    expect(document.querySelector('.notice.bad')).toBeNull()
    expect(calls.check.mock.calls.map(([body]) => body.hostname)).toEqual(hosts)
  })

  it('says under the field, as it is typed, the longest the list can take (#480)', () => {
    render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
    const field = screen.getByLabelText(t.hosts)
    expect(document.getElementById('tool-hostname-estimate')).toBeNull()
    fireEvent.change(field, { target: { value: 'one.example.com' } })
    expect(document.getElementById('tool-hostname-estimate')).toHaveTextContent('1 host, at most ~15 s if it does not answer')
    fireEvent.change(field, { target: { value: Array.from({ length: 30 }, (_, i) => `h${i}.example.com`).concat(['H0.example.com']).join('\n') } })
    expect(document.getElementById('tool-hostname-estimate')).toHaveTextContent('30 hosts, at most ~2 min if they do not answer')
    expect(calls.check).not.toHaveBeenCalled()
  })

  it('ties the estimate to the field rather than announcing it at each keystroke', () => {
    render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
    const field = screen.getByLabelText(t.hosts)
    fireEvent.change(field, { target: { value: 'one.example.com' } })
    const estimate = document.getElementById('tool-hostname-estimate')
    expect(estimate).not.toHaveAttribute('aria-live')
    expect(field.getAttribute('aria-describedby').split(' ')).toContain('tool-hostname-estimate')
    expect(field.getAttribute('aria-describedby').split(' ')).toContain('hint-tool-hostname')
  })

  it('says the longest time left while the list runs, the parallel checks counted (#480, #531)', async () => {
    const pending = held()
    open(SIX.slice(0, 5).join('\n'))
    await waitFor(() => expect(pending).toHaveLength(4))
    expect(progress()).toHaveTextContent('Checking: 0 of 5 done, at most ~30 s left')
    pending[0].answer()
    await waitFor(() => expect(pending).toHaveLength(5))
    expect(progress()).toHaveTextContent('Checking: 1 of 5 done, at most ~15 s left')
  })

  it('checks a repeated host once and says the repeats were removed', async () => {
    open('one.example.com\nONE.example.com:443\ntwo.example.com')
    await through(2, 2)
    expect(calls.check).toHaveBeenCalledTimes(2)
    expect(screen.getByText('1 repeated line removed.')).toBeInTheDocument()
  })

  it('keeps the single result for a single host', async () => {
    open('https://one.example.com:8443/')
    await screen.findByText(t.sslCheckResult)
    expect(calls.check).toHaveBeenCalledWith({ hostname: 'one.example.com', port: 8443, protocol: 'auto' })
    expect(screen.queryByRole('region', { name: t.batchResults })).toBeNull()
  })

  it('checks every host of the list with the protocol chosen, and shows the one used (#496)', async () => {
    calls.check = vi.fn(({ hostname, port, protocol }) => Promise.resolve({ data: { ...answerFor(hostname, port).data, protocol } }))
    render(<MemoryRouter><CertificateToolsPage /></MemoryRouter>)
    const select = screen.getByLabelText(en.common.protocol)
    expect(select).toHaveValue('auto')
    expect([...select.querySelectorAll('option')].map((o) => o.value)).toEqual(['auto', 'tls', 'smtp', 'imap', 'pop3', 'ldap', 'ftp'])
    fireEvent.change(select, { target: { value: 'smtp' } })
    fireEvent.change(screen.getByLabelText(t.hosts), { target: { value: 'mx1.example.com:2525\nmx2.example.com:2525' } })
    fireEvent.click(screen.getByText(t.checkSSL))
    await through(2, 2)
    expect(calls.check.mock.calls.map(([body]) => body.protocol)).toEqual(['smtp', 'smtp'])
    fireEvent.click(within(rows()[0]).getByRole('button', { name: /mx1\.example\.com/ }))
    const detail = document.getElementById('tool-ssl-row-0')
    expect(within(detail).getByText(en.common.protocol)).toBeInTheDocument()
    expect(within(detail).getByText('SMTP (STARTTLS)')).toBeInTheDocument()
  })
})
