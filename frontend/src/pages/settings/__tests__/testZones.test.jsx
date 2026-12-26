/**
 * Test zones of the sections, as the mockup's: the button,
 * its result on the same line in the tone of the outcome, a hint at rest.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import '../../__tests__/pageRenderingSetup.jsx'
import AuditSection from '../AuditSection'
import AutoRenewalSection from '../AutoRenewalSection'
import { blockedWhileSuspended } from '../../../components/shell/__tests__/writeGuardProbe'

const syslog = { enabled: true, host: '', port: 514, protocol: 'udp', categories: [] }
const audit = (props) => render(
  <AuditSection settings={{}} updateSetting={vi.fn()} hasPermission={() => true} syslogConfig={syslog}
    updateSyslogConfig={vi.fn()} handleTestSyslog={vi.fn()} {...props} />,
)
const ar = { enabled: true, days_before_expiry: 30, renewal_sources: ['acme'], notify_on_renewal: true, notify_on_failure: true, notify_emails: [] }

describe('section test zones', () => {
  it('offers the syslog test once syslog is on, with the hint at rest; off, its fields and its test are out of the way', () => {
    const { unmount } = audit()
    expect(screen.getByRole('button', { name: /settings.syslogTest/ })).toBeEnabled()
    expect(screen.getByText('settings.syslogTestSavedHint').closest('.test-result')).toHaveClass('muted')
    unmount()
    audit({ syslogConfig: { ...syslog, enabled: false } })
    expect(document.getElementById('set-syslog_enabled')).not.toBeNull()
    expect(document.getElementById('set-syslog_host')).toBeNull()
    expect(screen.queryByRole('button', { name: /settings.syslogTest/ })).toBeNull()
  })

  it('shows the syslog test result beside the button in its tone', () => {
    audit({ syslogTestResult: { ok: false, text: 'refused' } })
    const result = screen.getByRole('status')
    expect(result).toHaveTextContent('refused')
    expect(result).toHaveClass('bad')
    expect(result.closest('.settings-test')).toContainElement(screen.getByRole('button', { name: /settings.syslogTest/ }))
  })

  it('shows the auto-renewal run result beside Run now', () => {
    render(<AutoRenewalSection arSettings={ar} setArSettings={vi.fn()} arRunResult={{ ok: true, text: '2 renewed' }} handleArRunNow={vi.fn()} />)
    const result = screen.getByRole('status')
    expect(result).toHaveTextContent('2 renewed')
    expect(result).toHaveClass('good')
    expect(screen.getByRole('button', { name: /settings.autoRenewalSource_acme/ })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /settings.autoRenewalSource_est/ })).toHaveAttribute('aria-pressed', 'false')
  })

  it('offers approved requests as a renewal source the administrator ticks (#510)', () => {
    const setArSettings = vi.fn()
    render(<AutoRenewalSection arSettings={ar} setArSettings={setArSettings} arRunResult={null} handleArRunNow={vi.fn()} />)
    const approval = screen.getByRole('button', { name: /settings.autoRenewalSource_approval/ })
    expect(approval).toHaveAttribute('aria-pressed', 'false')
    approval.click()
    expect(setArSettings.mock.calls[0][0](ar).renewal_sources).toEqual(['acme', 'approval'])
  })
})

describe('AutoRenewalSection focus', () => {
  it('gives the focus back to Run now once the run ends', () => {
    const props = { arSettings: ar, setArSettings: vi.fn(), arRunResult: null, handleArRunNow: vi.fn() }
    const { rerender } = render(<AutoRenewalSection {...props} arRunning={false} />)
    const run = screen.getByText('settings.autoRenewalRunNow').closest('button')
    run.focus()
    // Disabled while it runs: the browser drops the focus to the page
    run.blur()
    rerender(<AutoRenewalSection {...props} arRunning />)
    expect(document.activeElement).toBe(document.body)
    rerender(<AutoRenewalSection {...props} arRunning={false} arRunResult={{ ok: true, text: 'done' }} />)
    expect(document.activeElement).toBe(run)
  })
})

describe('AutoRenewalSection write guard', () => {
  it('suspends Run now with the other writes', () => {
    render(<AutoRenewalSection arSettings={ar} setArSettings={vi.fn()} arRunResult={null} handleArRunNow={vi.fn()} />)
    expect(blockedWhileSuspended(screen.getByText('settings.autoRenewalRunNow').closest('button'))).toBe(true)
  })
})
